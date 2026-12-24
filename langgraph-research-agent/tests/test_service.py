import pytest
from research_agent import service

from research_agent.config import Settings
from research_agent.graph import build_graph
from research_agent.llm import OfflineLLM
from research_agent.nodes import PlanDecisionError
from research_agent.search import OfflineSearch
from research_agent.service import (
    ACTIVE,
    RunConflict,
    RunNotFound,
    decide_plan,
    get_run,
    resume,
    run,
    start,
    stream_events,
    stream_plan_decision,
    summarize_update,
    to_result,
)
from research_agent.state import Critique, Finding, Source

from .fakes import FlakyWriterLLM


def test_to_result_marks_cited_sources_and_unresolved_feedback():
    state = {
        "question": "q",
        "draft": "Answer [2].",
        "report": "Answer [2].\n\n## Sources",
        "subquestions": ["a"],
        "sources": [Source(url="https://a", title="A", content=""), Source(url="https://b", title="B", content="")],
        "critique": Critique(approved=False, feedback="vague"),
        "revision": 3,
    }
    result = to_result(state)
    assert [(s.n, s.cited) for s in result.sources] == [(1, False), (2, True)]
    assert result.approved is False
    assert result.reviewer_feedback == "vague"
    assert result.revisions == 3


def test_summarize_update_per_node():
    finding = Finding(query_index=1, query="q1", summary="s", source_urls=["https://a"])
    src = Source(url="https://a", title="A", content="long content not sent")
    assert summarize_update("researcher", {"findings": [finding], "sources": [src]}) == {
        "query": "q1",
        "query_index": 1,
        "sources": [{"url": "https://a", "title": "A"}],
        "summary": "s",
    }
    assert summarize_update("critic", {"critique": Critique(approved=True)})["approved"] is True
    assert summarize_update("unknown", {"x": 1}) == {}
    assert summarize_update("planner", None) == {"subquestions": []}


def test_stream_ends_with_the_same_result_as_run():
    settings = Settings()
    graph = build_graph(OfflineLLM(), OfflineSearch(), settings)
    events = list(stream_events(graph, "What is RAG?", settings))
    assert events[-1][0] == "done"
    assert events[-1][1] == run(graph, "What is RAG?", settings).model_dump()


# ------------------------------------------------------------ run lifecycle


def offline_graph(llm=None, settings=None):
    settings = settings or Settings()
    return build_graph(llm or OfflineLLM(), OfflineSearch(), settings), settings


def test_start_without_review_finishes_with_a_result():
    graph, settings = offline_graph()
    status = start(graph, "What is RAG?", settings)
    assert status.status == "done"
    assert status.result.approved is True
    assert get_run(graph, status.run_id) == status


def test_unknown_run_is_not_found():
    graph, _ = offline_graph()
    with pytest.raises(RunNotFound):
        get_run(graph, "nope")


def test_plan_review_round_trip():
    graph, settings = offline_graph()
    paused = start(graph, "What is RAG?", settings, review_plan=True)
    assert paused.status == "awaiting_plan"
    assert paused.result is None
    assert paused.subquestions[0] == "What is RAG?"

    with pytest.raises(PlanDecisionError):
        decide_plan(graph, paused.run_id, {"subquestions": []}, settings)
    assert get_run(graph, paused.run_id).status == "awaiting_plan"  # a bad answer keeps it paused

    done = decide_plan(graph, paused.run_id, {"subquestions": ["What is a vector database?"]}, settings)
    assert done.status == "done"
    assert done.subquestions == ["What is a vector database?"]
    assert any("vector-databases" in s.url for s in done.result.sources)

    with pytest.raises(RunConflict, match="done"):
        decide_plan(graph, paused.run_id, {"approve": True}, settings)


def test_a_failed_run_is_interrupted_and_can_be_resumed():
    graph, settings = offline_graph(FlakyWriterLLM())
    with pytest.raises(ConnectionError):
        start(graph, "What is RAG?", settings, run_id="crash-1")
    stopped = get_run(graph, "crash-1")
    assert stopped.status == "interrupted"
    assert len(stopped.subquestions) == 3  # planning and research were checkpointed

    done = resume(graph, "crash-1", settings)
    assert done.status == "done"
    assert "## Sources" in done.result.report
    with pytest.raises(RunConflict, match="only interrupted"):
        resume(graph, "crash-1", settings)


def test_a_run_in_progress_reports_running_and_rejects_a_second_driver():
    graph, settings = offline_graph(FlakyWriterLLM())
    with pytest.raises(ConnectionError):
        start(graph, "What is RAG?", settings, run_id="busy-1")
    with ACTIVE.hold("busy-1"):
        assert get_run(graph, "busy-1").status == "running"
        with pytest.raises(RunConflict, match="running"):
            resume(graph, "busy-1", settings)
        with pytest.raises(RunConflict, match="in progress"):
            start(graph, "What is RAG?", settings, run_id="busy-1")
    assert get_run(graph, "busy-1").status == "interrupted"


def test_streaming_pauses_with_a_plan_event_then_continues():
    graph, settings = offline_graph()
    events = list(stream_events(graph, "What is RAG?", settings, review_plan=True))
    assert events[0][0] == "run"
    run_id = events[0][1]["run_id"]
    assert [e for e, _ in events] == ["run", "node", "plan"]
    assert events[-1][1]["run_id"] == run_id

    with pytest.raises(PlanDecisionError):
        stream_plan_decision(graph, run_id, {"approve": False}, settings)  # raised before streaming

    rest = list(stream_plan_decision(graph, run_id, {"subquestions": ["What is FastAPI?"]}, settings))
    nodes = [d["node"] for e, d in rest if e == "node"]
    assert nodes[0] == "review_plan" and rest[1][1]["subquestions"] == ["What is FastAPI?"]
    assert nodes.count("researcher") == 1
    assert rest[-1][0] == "done"


# ------------------------------------------------------------------ run history
def test_list_runs_pages_newest_first_with_status():
    settings = Settings()
    graph = build_graph(OfflineLLM(), OfflineSearch(), settings)
    done = service.start(graph, "What is RAG?", settings, review_plan=False)
    paused = service.start(graph, "What is LangGraph?", settings, review_plan=True)

    page = service.list_runs(graph, limit=1)
    assert [r.run_id for r in page.runs] == [paused.run_id]
    assert page.runs[0].status == "awaiting_plan"
    assert page.runs[0].question == "What is LangGraph?"
    assert page.runs[0].approved is None
    assert page.next_cursor is not None

    rest = service.list_runs(graph, limit=1, cursor=page.next_cursor)
    assert [(r.run_id, r.status, r.approved) for r in rest.runs] == [(done.run_id, "done", True)]
    assert rest.next_cursor is None
    assert rest.runs[0].created_at <= rest.runs[0].updated_at


def test_list_runs_rejects_made_up_cursors():
    graph = build_graph(OfflineLLM(), OfflineSearch(), Settings())
    with pytest.raises(service.BadCursor):
        service.list_runs(graph, cursor="page-2")
    assert service.list_runs(graph).runs == []


# ------------------------------------------------------------- delete and prune
def test_delete_run():
    settings = Settings()
    graph = build_graph(OfflineLLM(), OfflineSearch(), settings)
    done = service.start(graph, "What is RAG?", settings)
    service.delete_run(graph, done.run_id)
    with pytest.raises(RunNotFound):
        get_run(graph, done.run_id)
    with pytest.raises(RunNotFound):
        service.delete_run(graph, done.run_id)


def test_running_runs_are_never_deleted_or_pruned():
    from datetime import timedelta

    settings = Settings()
    graph = build_graph(OfflineLLM(), OfflineSearch(), settings)
    paused = service.start(graph, "What is RAG?", settings, review_plan=True)
    with ACTIVE.hold(paused.run_id):
        with pytest.raises(RunConflict):
            service.delete_run(graph, paused.run_id)
        assert service.prune_runs(graph, timedelta(0)) == []
    assert get_run(graph, paused.run_id).status == "awaiting_plan"


def test_prune_runs_only_removes_runs_older_than_the_cutoff():
    from datetime import datetime, timedelta, timezone

    settings = Settings()
    graph = build_graph(OfflineLLM(), OfflineSearch(), settings)
    old = service.start(graph, "What is RAG?", settings)
    new = service.start(graph, "What is LangGraph?", settings)
    new_record = next(r for r in service.history.list_runs(graph.checkpointer, 10) if r.run_id == new.run_id)

    # "now" is a day after the newer run, and the window is a day: only the older run is out.
    now = new_record.updated_at + timedelta(days=1)
    assert service.prune_runs(graph, timedelta(days=1), now=now) == [old.run_id]
    assert [r.run_id for r in service.list_runs(graph).runs] == [new.run_id]
    assert service.prune_runs(graph, timedelta(days=30), now=datetime.now(timezone.utc)) == []


def test_result_lists_failed_searches_only():
    from research_agent.service import to_result
    from research_agent.state import Finding

    state = {
        "question": "q",
        "subquestions": ["a", "b"],
        "findings": [
            Finding(query_index=0, query="a", summary="ok", source_urls=["https://x"]),
            Finding(query_index=1, query="b", summary="Search failed: HTTP 429", error="HTTP 429"),
        ],
    }
    result = to_result(state)
    assert [f.model_dump() for f in result.search_failures] == [{"query": "b", "error": "HTTP 429"}]


def test_findings_from_older_checkpoints_load_without_an_error_field():
    from research_agent.state import Finding

    old = Finding.model_validate({"query_index": 0, "query": "a", "summary": "s", "source_urls": []})
    assert old.error == ""
