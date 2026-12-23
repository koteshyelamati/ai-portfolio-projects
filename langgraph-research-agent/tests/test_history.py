from datetime import datetime, timedelta, timezone

import pytest
from langgraph.checkpoint.base.id import uuid6
from langgraph.checkpoint.memory import InMemorySaver

from research_agent import history
from research_agent.checkpoint import serializer, sqlite_checkpointer
from research_agent.config import Settings
from research_agent.graph import build_graph, recursion_limit
from research_agent.llm import OfflineLLM
from research_agent.search import OfflineSearch


def run(graph, thread_id, question="What is RAG?"):
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": recursion_limit(Settings())}
    graph.invoke({"question": question}, config)


class OnlyListSaver(InMemorySaver):
    """Hides the in-memory fast path, to exercise the generic ``list`` fallback."""


@pytest.fixture(params=["memory", "sqlite", "generic"])
def saver(request, tmp_path, monkeypatch):
    if request.param == "sqlite":
        return sqlite_checkpointer(tmp_path / "runs.db")
    if request.param == "generic":
        monkeypatch.setattr(history, "InMemorySaver", type("Nothing", (), {}))
        return OnlyListSaver(serde=serializer())
    return InMemorySaver(serde=serializer())


def test_checkpoint_time_reads_the_uuid6_timestamp():
    before = datetime.now(timezone.utc)
    stamp = history.checkpoint_time(str(uuid6()))
    assert before - timedelta(seconds=1) <= stamp <= datetime.now(timezone.utc) + timedelta(seconds=1)
    with pytest.raises(ValueError):
        history.checkpoint_time("12345678-1234-4234-8234-123456789abc")  # uuid4


def test_checkpoint_id_at_sorts_below_ids_minted_later():
    now = datetime.now(timezone.utc)
    later = str(uuid6())
    assert history.checkpoint_id_at(now - timedelta(milliseconds=1)) < later
    assert history.checkpoint_id_at(now + timedelta(seconds=5)) > later
    with pytest.raises(ValueError):
        history.checkpoint_id_at(datetime.now())  # naive


def test_is_cursor():
    assert history.is_cursor(str(uuid6()))
    assert not history.is_cursor("nope")
    assert not history.is_cursor("12345678-1234-4234-8234-123456789abc")


def test_lists_runs_newest_first_and_pages(saver):
    graph = build_graph(OfflineLLM(), OfflineSearch(), Settings(), checkpointer=saver)
    for thread_id in ("a", "b", "c"):
        run(graph, thread_id)
    run(graph, "a", "What is LangGraph?")  # a second question on "a" makes it the newest

    records = history.list_runs(saver, 10)
    assert [r.run_id for r in records] == ["a", "c", "b"]
    for r in records:
        assert r.first_checkpoint < r.last_checkpoint
        assert r.created_at <= r.updated_at

    first = history.list_runs(saver, 2)
    assert [r.run_id for r in first] == ["a", "c"]
    rest = history.list_runs(saver, 2, before=first[-1].last_checkpoint)
    assert [r.run_id for r in rest] == ["b"]
    assert history.list_runs(saver, 0) == []


def test_deletes_and_finds_old_runs(saver):
    graph = build_graph(OfflineLLM(), OfflineSearch(), Settings(), checkpointer=saver)
    run(graph, "old")
    cutoff = datetime.now(timezone.utc) + timedelta(milliseconds=1)
    # uuid6 has 100 ns resolution, so a short pause separates the two runs.
    while history.checkpoint_id_at(cutoff) > str(uuid6()):
        pass
    run(graph, "new")

    assert [r.run_id for r in history.runs_updated_before(saver, cutoff)] == ["old"]
    assert history.delete_runs(saver, ["old"]) == 1
    assert [r.run_id for r in history.list_runs(saver, 10)] == ["new"]
    assert graph.get_state({"configurable": {"thread_id": "old"}}).values == {}
