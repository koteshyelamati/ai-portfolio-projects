"""Run the graph and shape its output for the API and the CLI."""

from __future__ import annotations

import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator, Literal

from langgraph.types import Command

from pydantic import BaseModel

from . import history
from .config import Settings
from .graph import recursion_limit
from .nodes import apply_plan_decision, cited_numbers
from .state import Critique, Finding, ResearchState, Source


class SourceOut(BaseModel):
    n: int
    url: str
    title: str
    cited: bool


class SearchFailure(BaseModel):
    query: str
    error: str


class ResearchResult(BaseModel):
    question: str
    report: str
    answer: str
    subquestions: list[str]
    sources: list[SourceOut]
    approved: bool
    revisions: int
    reviewer_feedback: str = ""
    # Searches that failed (rate limits, outages): a thin answer may be the search's fault.
    search_failures: list[SearchFailure] = []


def to_result(state: ResearchState) -> ResearchResult:
    draft = state.get("draft", "")
    cited = cited_numbers(draft)
    critique = state.get("critique")
    return ResearchResult(
        question=state["question"],
        report=state.get("report", draft),
        answer=draft,
        subquestions=state.get("subquestions", []),
        sources=[
            SourceOut(n=i, url=s.url, title=s.title, cited=i in cited)
            for i, s in enumerate(state.get("sources", []), start=1)
        ],
        approved=bool(critique and critique.approved),
        revisions=state.get("revision", 0),
        reviewer_feedback="" if critique is None or critique.approved else critique.feedback,
        search_failures=[
            SearchFailure(query=f.query, error=f.error) for f in state.get("findings", []) if f.error
        ],
    )


def new_run_id() -> str:
    return uuid.uuid4().hex


def run_config(settings: Settings, run_id: str | None = None) -> dict:
    """Graph config for one run; the run id is the checkpointer's thread id."""
    return {
        "recursion_limit": recursion_limit(settings),
        "configurable": {"thread_id": run_id or new_run_id()},
    }


RunState = Literal["awaiting_plan", "running", "interrupted", "done"]


class RunStatus(BaseModel):
    """Where a run is: waiting for plan review, running, stopped part-way, or done."""

    run_id: str
    status: RunState
    question: str
    subquestions: list[str]
    result: ResearchResult | None = None


class RunNotFound(LookupError):
    pass


class RunConflict(RuntimeError):
    """The run exists but can't do what was asked in its current state."""


class ActiveRuns:
    """Which runs this process is executing, so a run is never driven twice at once.

    Checkpoints alone can't tell a crashed run from one that is still going.
    This is per process; with several workers, route a run's requests to one.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running: set[str] = set()

    def is_running(self, run_id: str) -> bool:
        with self._lock:
            return run_id in self._running

    @contextmanager
    def hold(self, run_id: str) -> Iterator[None]:
        with self._lock:
            if run_id in self._running:
                raise RunConflict("run is already in progress")
            self._running.add(run_id)
        try:
            yield
        finally:
            with self._lock:
                self._running.discard(run_id)


ACTIVE = ActiveRuns()


def get_run(graph, run_id: str) -> RunStatus:
    snapshot = graph.get_state({"configurable": {"thread_id": run_id}})
    values = snapshot.values
    if not values:
        raise RunNotFound(run_id)
    if ACTIVE.is_running(run_id):
        status: RunState = "running"
    elif snapshot.interrupts:
        status = "awaiting_plan"  # review_plan is the only node that interrupts
    elif not snapshot.next and "report" in values:
        status = "done"
    else:
        status = "interrupted"  # stopped mid-run, e.g. the process died; resumable
    return RunStatus(
        run_id=run_id,
        status=status,
        question=values["question"],
        subquestions=values.get("subquestions", []),
        result=to_result(values) if status == "done" else None,
    )


class RunSummary(BaseModel):
    """One row of the run history."""

    run_id: str
    status: RunState
    question: str
    created_at: datetime
    updated_at: datetime
    approved: bool | None = None  # only known once a run is done


class RunPage(BaseModel):
    runs: list[RunSummary]
    next_cursor: str | None = None


class BadCursor(ValueError):
    pass


def list_runs(graph, limit: int = 20, cursor: str | None = None) -> RunPage:
    """Runs newest first; pass ``next_cursor`` back as ``cursor`` for the next page."""
    if cursor is not None and not history.is_cursor(cursor):
        raise BadCursor("cursor must be a next_cursor value from a previous page")
    records = history.list_runs(graph.checkpointer, limit + 1, before=cursor)
    page, more = records[:limit], len(records) > limit
    runs = []
    for record in page:
        try:
            status = get_run(graph, record.run_id)
        except RunNotFound:  # deleted between the index read and now
            continue
        runs.append(
            RunSummary(
                run_id=record.run_id,
                status=status.status,
                question=status.question,
                created_at=record.created_at,
                updated_at=record.updated_at,
                approved=status.result.approved if status.result else None,
            )
        )
    return RunPage(runs=runs, next_cursor=page[-1].last_checkpoint if more else None)


def delete_run(graph, run_id: str) -> None:
    """Remove a run and all its checkpoints. Runs in progress can't be deleted."""
    get_run(graph, run_id)  # 404 for unknown ids
    with ACTIVE.hold(run_id):  # RunConflict while running; blocks a start meanwhile
        graph.checkpointer.delete_thread(run_id)


def prune_runs(graph, older_than: timedelta, now: datetime | None = None) -> list[str]:
    """Delete runs not updated within ``older_than``; returns the deleted run ids.

    Runs this process is executing are skipped, however old their last checkpoint.
    """
    cutoff = (now or datetime.now(timezone.utc)) - older_than
    deleted = []
    for record in history.runs_updated_before(graph.checkpointer, cutoff):
        try:
            with ACTIVE.hold(record.run_id):
                graph.checkpointer.delete_thread(record.run_id)
        except RunConflict:
            continue
        deleted.append(record.run_id)
    return deleted


def _start_input(question: str, review_plan: bool | None) -> dict:
    data: dict[str, Any] = {"question": question}
    if review_plan is not None:
        data["review_plan"] = review_plan
    return data


def _check_plan_decision(graph, run_id: str, decision: Any, settings: Settings) -> None:
    current = get_run(graph, run_id)
    if current.status != "awaiting_plan":
        raise RunConflict(f"run is {current.status}, not awaiting plan review")
    # Validate before resuming, so a bad answer is a 4xx and the run stays paused.
    apply_plan_decision(decision, current.subquestions, settings.max_subquestions)


def _check_resumable(graph, run_id: str) -> None:
    current = get_run(graph, run_id)
    if current.status != "interrupted":
        raise RunConflict(f"run is {current.status}; only interrupted runs can be resumed")


def start(
    graph, question: str, settings: Settings, review_plan: bool | None = None, run_id: str | None = None
) -> RunStatus:
    run_id = run_id or new_run_id()
    with ACTIVE.hold(run_id):
        graph.invoke(_start_input(question, review_plan), run_config(settings, run_id))
    return get_run(graph, run_id)


def decide_plan(graph, run_id: str, decision: Any, settings: Settings) -> RunStatus:
    _check_plan_decision(graph, run_id, decision, settings)
    with ACTIVE.hold(run_id):
        graph.invoke(Command(resume=decision), run_config(settings, run_id))
    return get_run(graph, run_id)


def resume(graph, run_id: str, settings: Settings) -> RunStatus:
    """Continue a run that stopped part-way from its last checkpoint."""
    _check_resumable(graph, run_id)
    with ACTIVE.hold(run_id):
        graph.invoke(None, run_config(settings, run_id))
    return get_run(graph, run_id)


def run(graph, question: str, settings: Settings) -> ResearchResult:
    """Research a question start to finish, never pausing for plan review."""
    status = start(graph, question, settings, review_plan=False)
    assert status.result is not None
    return status.result


def summarize_update(node: str, update: dict[str, Any]) -> dict[str, Any]:
    """A compact, JSON-safe view of one node's state update for progress events."""
    update = update or {}
    if node in ("planner", "review_plan"):
        return {"subquestions": update.get("subquestions", [])}
    if node == "researcher":
        findings: list[Finding] = update.get("findings", [])
        sources: list[Source] = update.get("sources", [])
        finding = findings[0] if findings else None
        return {
            "query": finding.query if finding else "",
            "query_index": finding.query_index if finding else None,
            "sources": [{"url": s.url, "title": s.title} for s in sources],
            "summary": finding.summary if finding else "",
        }
    if node == "writer":
        return {"revision": update.get("revision"), "draft": update.get("draft", "")}
    if node == "critic":
        critique: Critique | None = update.get("critique")
        if critique is None:
            return {}
        return {
            "approved": critique.approved,
            "feedback": critique.feedback,
            "follow_up_queries": critique.follow_up_queries,
        }
    if node == "finalize":
        return {"report": update.get("report", "")}
    return {}


Event = tuple[str, dict[str, Any]]


def _stream(graph, graph_input: Any, settings: Settings, run_id: str) -> Iterator[Event]:
    yield "run", {"run_id": run_id}
    config = run_config(settings, run_id)
    with ACTIVE.hold(run_id):
        for payload in graph.stream(graph_input, config, stream_mode="updates"):
            for node, update in payload.items():
                if node == "__interrupt__" or (node == "review_plan" and not update):
                    continue  # the pause is reported below; a pass-through review is noise
                yield "node", {"node": node, **summarize_update(node, update)}
    status = get_run(graph, run_id)
    if status.status == "awaiting_plan":
        yield "plan", {"run_id": run_id, "question": status.question, "subquestions": status.subquestions}
    elif status.result is not None:
        yield "done", status.result.model_dump()
    else:  # pragma: no cover - a stream that ends without finishing or pausing is a bug
        raise RuntimeError(f"run {run_id} stopped with status {status.status}")


def stream_events(
    graph, question: str, settings: Settings, review_plan: bool | None = None, run_id: str | None = None
) -> Iterator[Event]:
    """``run`` with the id, a ``node`` event per step, then ``done`` (or ``plan`` if paused)."""
    run_id = run_id or new_run_id()
    return _stream(graph, _start_input(question, review_plan), settings, run_id)


def stream_plan_decision(graph, run_id: str, decision: Any, settings: Settings) -> Iterator[Event]:
    """Validate now (so errors can still be an HTTP status), then stream the rest of the run."""
    _check_plan_decision(graph, run_id, decision, settings)
    return _stream(graph, Command(resume=decision), settings, run_id)


def stream_resume(graph, run_id: str, settings: Settings) -> Iterator[Event]:
    _check_resumable(graph, run_id)
    return _stream(graph, None, settings, run_id)
