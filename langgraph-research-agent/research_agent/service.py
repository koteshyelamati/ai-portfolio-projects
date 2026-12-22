"""Run the graph and shape its output for the API and the CLI."""

from __future__ import annotations

import uuid
from typing import Any, Iterator

from pydantic import BaseModel

from .config import Settings
from .graph import recursion_limit
from .nodes import cited_numbers
from .state import Critique, Finding, ResearchState, Source


class SourceOut(BaseModel):
    n: int
    url: str
    title: str
    cited: bool


class ResearchResult(BaseModel):
    question: str
    report: str
    answer: str
    subquestions: list[str]
    sources: list[SourceOut]
    approved: bool
    revisions: int
    reviewer_feedback: str = ""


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
    )


def new_run_id() -> str:
    return uuid.uuid4().hex


def run_config(settings: Settings, run_id: str | None = None) -> dict:
    """Graph config for one run; the run id is the checkpointer's thread id."""
    return {
        "recursion_limit": recursion_limit(settings),
        "configurable": {"thread_id": run_id or new_run_id()},
    }


def run(graph, question: str, settings: Settings) -> ResearchResult:
    return to_result(graph.invoke({"question": question}, run_config(settings)))


def summarize_update(node: str, update: dict[str, Any]) -> dict[str, Any]:
    """A compact, JSON-safe view of one node's state update for progress events."""
    update = update or {}
    if node == "planner":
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


def stream_events(graph, question: str, settings: Settings) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield ``("node", {...})`` per node update, then ``("done", result)``."""
    state: dict[str, Any] = {"question": question}
    for chunk in graph.stream({"question": question}, run_config(settings), stream_mode=["updates", "values"]):
        mode, payload = chunk
        if mode == "values":
            state = payload
            continue
        for node, update in payload.items():
            yield "node", {"node": node, **summarize_update(node, update)}
    yield "done", to_result(state).model_dump()
