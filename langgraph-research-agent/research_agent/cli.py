"""Command line: ``python -m research_agent "question" [--stream] [--json]``."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence, TextIO

from .config import Settings
from .graph import build_default_graph
from .service import ResearchResult, run, stream_events


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="research_agent",
        description="Research a question with a LangGraph planner/researcher/writer/critic graph.",
    )
    parser.add_argument("question", help="the question to research")
    parser.add_argument("--stream", action="store_true", help="print each step to stderr as it happens")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    parser.add_argument("--max-revisions", type=int, help="override RESEARCH_MAX_REVISIONS")
    return parser


def describe(event: dict) -> str:
    node = event["node"]
    if node == "planner":
        return "plan: " + " | ".join(event["subquestions"])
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


def main(
    argv: Sequence[str] | None = None,
    graph=None,
    settings: Settings | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    parser = build_parser()
    args = parser.parse_args(argv)
    question = " ".join(args.question.split())
    if len(question) < 3:
        parser.error("question must be at least 3 characters")
    try:
        settings = settings or Settings.from_env()
        if args.max_revisions is not None:
            settings = Settings(**{**settings.__dict__, "max_revisions": args.max_revisions})
    except ValueError as exc:
        print(f"configuration error: {exc}", file=err)
        return 2

    try:
        graph = graph if graph is not None else build_default_graph(settings)
        if args.stream:
            result = None
            for kind, data in stream_events(graph, question, settings):
                if kind == "node" and data["node"] != "finalize":
                    print(describe(data), file=err, flush=True)
                elif kind == "done":
                    result = ResearchResult(**data)
        else:
            result = run(graph, question, settings)
    except Exception as exc:  # report, don't dump a traceback on users
        print(f"research failed: {exc.__class__.__name__}: {exc}", file=err)
        return 1

    if args.json:
        print(json.dumps(result.model_dump(), indent=2, ensure_ascii=False), file=out)
    else:
        print(result.report, file=out)
    return 0
