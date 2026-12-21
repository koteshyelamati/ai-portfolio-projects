import httpx

from research_agent.config import Settings
from research_agent.fetch import PageFetcher
from research_agent.nodes import MAX_SOURCE_CHARS, Nodes
from research_agent.search import SearchResult

from .fakes import FakeSearch, ScriptedLLM


def nodes(llm=None, search=None, fetcher=None, **settings):
    return Nodes(llm=llm or ScriptedLLM(), search=search or FakeSearch(), settings=Settings(**settings), fetcher=fetcher)


def test_planner_cleans_dedupes_and_caps_queries():
    llm = ScriptedLLM(plan=["  What   is RAG? ", "what is rag?", "", "RAG costs", "RAG risks"])
    out = nodes(llm, max_subquestions=3).planner({"question": "Tell me about RAG"})
    assert out == {"subquestions": ["What is RAG?", "RAG costs", "RAG risks"], "revision": 0}


def test_planner_falls_back_to_the_question():
    out = nodes(ScriptedLLM(plan=[])).planner({"question": "What is RAG?"})
    assert out["subquestions"] == ["What is RAG?"]


def test_fan_out_sends_one_task_per_subquestion():
    sends = nodes().fan_out({"question": "q", "subquestions": ["a", "b", "c"]}, start=1)
    assert [(s.node, s.arg["query"], s.arg["query_index"]) for s in sends] == [
        ("researcher", "b", 1),
        ("researcher", "c", 2),
    ]


def test_researcher_returns_sources_and_finding():
    search = FakeSearch({"what is rag": [SearchResult("https://a", "A", "RAG retrieves documents."), SearchResult("https://b", "B", "Unrelated.")]})
    out = nodes(search=search, results_per_query=2).researcher({"question": "q", "query": "what is rag", "query_index": 4})
    assert [(s.url, s.query_index, s.rank) for s in out["sources"]] == [("https://a", 4, 0), ("https://b", 4, 1)]
    [finding] = out["findings"]
    assert finding.query_index == 4
    assert finding.source_urls == ["https://a", "https://b"]
    assert "RAG retrieves documents." in finding.summary


def test_researcher_turns_search_errors_into_a_finding():
    out = nodes(search=FakeSearch(fail={"q"})).researcher({"question": "q", "query": "q", "query_index": 0})
    assert "sources" not in out
    assert out["findings"][0].summary.startswith("Search failed: rate limit")


def test_researcher_reads_pages_when_a_fetcher_is_configured():
    page = "<p>" + "Filler text about nothing. " * 80 + "</p><p>LangGraph checkpointers persist state between steps.</p>"

    def handler(request):
        if request.url.host == "a.example":
            return httpx.Response(200, html=page)
        return httpx.Response(500)

    fetcher = PageFetcher(client=httpx.Client(transport=httpx.MockTransport(handler)), resolve=lambda h: ["93.184.215.14"])
    search = FakeSearch({"langgraph checkpointers": [SearchResult("https://a.example/p", "A", "short snippet"), SearchResult("https://b.example/p", "B", "fallback snippet")]})
    out = nodes(search=search, fetcher=fetcher).researcher({"question": "q", "query": "langgraph checkpointers", "query_index": 0})
    a, b = out["sources"]
    assert "persist state between steps" in a.content
    assert len(a.content) <= MAX_SOURCE_CHARS
    assert b.content == "fallback snippet"  # page failed → keep the snippet
