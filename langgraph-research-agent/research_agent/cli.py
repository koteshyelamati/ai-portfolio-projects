"""Command line: ``python -m research_agent "question" [--stream] [--json] [--review-plan]``.

Stored runs (with a checkpoint DB): ``--list-runs [N]``, ``--delete-run ID``, ``--prune-runs DAYS``.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from typing import Iterator, Sequence, TextIO

from .config import Settings
from .graph import build_default_graph
from .nodes import PlanDecisionError
from .service import (
    RunConflict,
    RunNotFound,
    RunStatus,
    decide_plan,
    delete_run,
    get_run,
    list_runs,
    new_run_id,
    prune_runs,
    resume,
    start,
    stream_events,
    stream_plan_decision,
    stream_resume,
)

PLAN_SEPARATOR = "|"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="research_agent",
        description="Research a question with a LangGraph planner/researcher/writer/critic graph.",
    )
    parser.add_argument("question", nargs="?", help="the question to research")
    parser.add_argument("--stream", action="store_true", help="print each step to stderr as it happens")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    parser.add_argument("--max-revisions", type=int, help="override RESEARCH_MAX_REVISIONS")
    parser.add_argument(
        "--review-plan", action="store_true", help="show the sub-questions and wait for approval or edits"
    )
    parser.add_argument(
        "--resume", metavar="RUN_ID", help="continue a paused or interrupted run (needs --checkpoint-db)"
    )
    parser.add_argument("--checkpoint-db", metavar="PATH", help="override RESEARCH_CHECKPOINT_DB")
    admin = parser.add_mutually_exclusive_group()
    admin.add_argument(
        "--list-runs", nargs="?", const=20, type=int, metavar="N", help="list the N newest runs (default 20)"
    )
    admin.add_argument("--delete-run", metavar="RUN_ID", help="delete a run and its checkpoints")
    admin.add_argument(
        "--prune-runs", type=int, metavar="DAYS", help="delete runs not updated in the last DAYS days"
    )
    return parser


def format_runs(page) -> str:
    if not page.runs:
        return "no runs"
    lines = []
    for r in page.runs:
        when = r.updated_at.strftime("%Y-%m-%d %H:%M")
        lines.append(f"{r.run_id}  {r.status:<13}  {when}  {r.question}")
    return "\n".join(lines)


def admin_command(args, settings: Settings, graph, out: TextIO, err: TextIO) -> int:
    """--list-runs / --delete-run / --prune-runs: work on stored runs, research nothing."""
    if settings.checkpoint_db is None and graph is None:
        print("configuration error: run management needs --checkpoint-db or RESEARCH_CHECKPOINT_DB", file=err)
        return 2
    graph = graph if graph is not None else build_default_graph(settings)
    if args.list_runs is not None:
        if not 1 <= args.list_runs <= 100:
            print("--list-runs takes a number from 1 to 100", file=err)
            return 2
        print(format_runs(list_runs(graph, args.list_runs)), file=out)
        return 0
    if args.delete_run is not None:
        try:
            delete_run(graph, args.delete_run)
        except RunNotFound:
            print(f"unknown run id: {args.delete_run}", file=err)
            return 1
        except RunConflict as exc:
            print(f"can't delete run {args.delete_run}: {exc}", file=err)
            return 1
        print(f"deleted {args.delete_run}", file=out)
        return 0
    if args.prune_runs < 1:
        print("--prune-runs takes a number of days (1 or more)", file=err)
        return 2
    deleted = prune_runs(graph, timedelta(days=args.prune_runs))
    print(f"deleted {len(deleted)} run(s) not updated in {args.prune_runs} day(s)", file=out)
    return 0


def describe(event: dict) -> str:
    node = event["node"]
    if node == "planner":
        return "plan: " + " | ".join(event["subquestions"])
    if node == "review_plan":
        return "plan (edited): " + " | ".join(event["subquestions"])
    if node == "researcher":
        if not event["sources"] and event.get("summary", "").startswith("Search failed"):
            return f"research [{event['query_index']}] {event['query']!r}: {event['summary']}"
        return f"research [{event['query_index']}] {event['query']!r}: {len(event['sources'])} source(s)"
    if node == "writer":
        return f"draft {event['revision']} written ({len(event['draft'].split())} words)"
    if node == "critic":
        if event.get("approved"):
            return "review: approved"
        more = f"; searching {event['follow_up_queries']}" if event.get("follow_up_queries") else ""
        return f"review: changes requested — {event.get('feedback', '')}{more}"
    return node


def ask_for_plan(status: RunStatus, inp: TextIO, err: TextIO) -> dict:
    """Show the plan; Enter approves, anything else replaces it (``a | b | c``)."""
    print("Proposed sub-questions:", file=err)
    for i, q in enumerate(status.subquestions, start=1):
        print(f"  {i}. {q}", file=err)
    print(
        f"Press Enter to approve, or type replacements separated by '{PLAN_SEPARATOR}': ",
        end="",
        file=err,
        flush=True,
    )
    line = inp.readline()
    if not line:
        raise EOFError("no answer to the plan review (stdin closed)")
    line = line.strip()
    if not line:
        return {"approve": True}
    return {"subquestions": [q.strip() for q in line.split(PLAN_SEPARATOR)]}


class Runner:
    """Drive one run through its steps, streaming progress if asked."""

    def __init__(self, graph, settings: Settings, stream: bool, err: TextIO) -> None:
        self.graph, self.settings, self.stream, self.err = graph, settings, stream, err

    def _consume(self, events: Iterator[tuple[str, dict]], run_id: str) -> RunStatus:
        for kind, data in events:
            if kind == "node" and data["node"] != "finalize":
                print(describe(data), file=self.err, flush=True)
        return get_run(self.graph, run_id)

    def start(self, question: str, review_plan: bool, run_id: str) -> RunStatus:
        if self.stream:
            events = stream_events(self.graph, question, self.settings, review_plan=review_plan, run_id=run_id)
            return self._consume(events, run_id)
        return start(self.graph, question, self.settings, review_plan=review_plan, run_id=run_id)

    def decide(self, run_id: str, decision: dict) -> RunStatus:
        if self.stream:
            return self._consume(stream_plan_decision(self.graph, run_id, decision, self.settings), run_id)
        return decide_plan(self.graph, run_id, decision, self.settings)

    def resume(self, run_id: str) -> RunStatus:
        if self.stream:
            return self._consume(stream_resume(self.graph, run_id, self.settings), run_id)
        return resume(self.graph, run_id, self.settings)


def main(
    argv: Sequence[str] | None = None,
    graph=None,
    settings: Settings | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
    inp: TextIO | None = None,
) -> int:
    out, err, inp = out or sys.stdout, err or sys.stderr, inp or sys.stdin
    parser = build_parser()
    args = parser.parse_args(argv)
    admin = args.list_runs is not None or args.delete_run is not None or args.prune_runs is not None
    if admin and (args.question is not None or args.resume is not None):
        parser.error("--list-runs, --delete-run and --prune-runs don't take a question or --resume")
    if not admin and (args.question is None) == (args.resume is None):
        parser.error("give a question, or --resume RUN_ID, but not both")
    question = " ".join((args.question or "").split())
    if args.question is not None and len(question) < 3:
        parser.error("question must be at least 3 characters")
    try:
        settings = settings or Settings.from_env()
        overrides = {}
        if args.max_revisions is not None:
            overrides["max_revisions"] = args.max_revisions
        if args.checkpoint_db is not None:
            overrides["checkpoint_db"] = args.checkpoint_db
        if overrides:
            settings = Settings(**{**settings.__dict__, **overrides})
    except ValueError as exc:
        print(f"configuration error: {exc}", file=err)
        return 2
    if admin:
        return admin_command(args, settings, graph, out, err)
    if args.resume and settings.checkpoint_db is None and graph is None:
        print("configuration error: --resume needs --checkpoint-db or RESEARCH_CHECKPOINT_DB", file=err)
        return 2

    run_id = args.resume or new_run_id()
    # The id is only worth showing when the run can be looked up again or is being watched.
    show_id = args.stream or args.review_plan or settings.checkpoint_db is not None
    try:
        graph = graph if graph is not None else build_default_graph(settings)
        runner = Runner(graph, settings, args.stream, err)
        if show_id:
            print(f"run: {run_id}", file=err, flush=True)
        if args.resume:
            status = get_run(graph, run_id)
            if status.status == "interrupted":
                status = runner.resume(run_id)
        else:
            status = runner.start(question, args.review_plan, run_id)
        while status.status == "awaiting_plan":
            try:
                status = runner.decide(run_id, ask_for_plan(status, inp, err))
            except PlanDecisionError as exc:
                print(f"invalid plan: {exc}", file=err)
    except RunNotFound:
        print(f"unknown run id: {run_id}", file=err)
        return 1
    except RunConflict as exc:
        print(f"can't continue run {run_id}: {exc}", file=err)
        return 1
    except EOFError as exc:
        hint = f"; resume later with --resume {run_id}" if settings.checkpoint_db else ""
        print(f"\n{exc}{hint}", file=err)
        return 1
    except Exception as exc:  # report, don't dump a traceback on users
        print(f"research failed: {exc.__class__.__name__}: {exc}", file=err)
        if settings.checkpoint_db is not None:
            print(f"resume with: --resume {run_id}", file=err)
        return 1

    result = status.result
    if result is None:  # pragma: no cover - the loop above only exits when done
        print(f"run {run_id} is {status.status}", file=err)
        return 1
    for failure in result.search_failures:
        print(f"warning: search failed for {failure.query!r}: {failure.error}", file=err)
    if args.json:
        print(json.dumps(result.model_dump(), indent=2, ensure_ascii=False), file=out)
    else:
        print(result.report, file=out)
    return 0
