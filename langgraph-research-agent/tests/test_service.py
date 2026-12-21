from research_agent.config import Settings
from research_agent.graph import build_graph
from research_agent.llm import OfflineLLM
from research_agent.search import OfflineSearch
from research_agent.service import run, stream_events, summarize_update, to_result
from research_agent.state import Critique, Finding, Source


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
