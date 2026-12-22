import warnings

from langgraph.checkpoint.memory import InMemorySaver

from research_agent.checkpoint import build_checkpointer, sqlite_checkpointer
from research_agent.config import Settings
from research_agent.graph import build_graph, recursion_limit
from research_agent.llm import OfflineLLM
from research_agent.search import OfflineSearch
from research_agent.state import Critique, Source


def config(thread_id):
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": recursion_limit(Settings())}


def test_in_memory_by_default():
    assert isinstance(build_checkpointer(Settings()), InMemorySaver)


def test_sqlite_run_survives_a_new_connection(tmp_path):
    db = tmp_path / "nested" / "runs.db"
    settings = Settings(checkpoint_db=str(db))
    graph = build_graph(OfflineLLM(), OfflineSearch(), settings, checkpointer=build_checkpointer(settings))
    graph.invoke({"question": "What is RAG?"}, config("run-1"))
    assert db.exists()

    # A fresh process: new connection, new graph, same file.
    reopened = build_graph(OfflineLLM(), OfflineSearch(), settings, checkpointer=sqlite_checkpointer(db))
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # no "unregistered type" warnings for our state models
        values = reopened.get_state(config("run-1")).values
    assert isinstance(values["sources"][0], Source)
    assert isinstance(values["critique"], Critique)
    assert values["critique"].approved is True
    assert "## Sources" in values["report"]
    assert reopened.get_state(config("unknown")).values == {}
