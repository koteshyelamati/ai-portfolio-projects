import json

import httpx
import pytest

from research_agent.config import Settings
from research_agent.search import (
    OfflineSearch,
    SearchError,
    TavilySearch,
    WikipediaSearch,
    build_search,
)


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


NO_SLEEP = lambda seconds: None  # noqa: E731


def test_tavily_sends_key_and_parses_results():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "results": [
                    {"url": "https://a.com", "title": "A", "content": "alpha"},
                    {"url": "https://b.com", "title": "", "content": "beta"},
                    {"url": "https://c.com", "title": "no content"},
                ]
            },
        )

    results = TavilySearch("tvly-key", client=client(handler), sleep=NO_SLEEP).search("langgraph", 3)
    assert seen["auth"] == "Bearer tvly-key"
    assert seen["body"] == {"query": "langgraph", "max_results": 3, "search_depth": "basic"}
    assert [(r.url, r.title) for r in results] == [("https://a.com", "A"), ("https://b.com", "https://b.com")]


@pytest.mark.parametrize(
    "status,message", [(401, "rejected the API key"), (429, "rate limit"), (500, "HTTP 500")]
)
def test_tavily_maps_http_errors(status, message):
    search = TavilySearch("k", client=client(lambda r: httpx.Response(status)), sleep=NO_SLEEP)
    with pytest.raises(SearchError, match=message):
        search.search("q", 3)


def test_tavily_network_errors_become_search_errors():
    def handler(request):
        raise httpx.ConnectTimeout("slow", request=request)

    with pytest.raises(SearchError, match="ConnectTimeout"):
        TavilySearch("k", client=client(handler), sleep=NO_SLEEP).search("q", 3)


def test_tavily_rejects_non_json():
    search = TavilySearch("k", client=client(lambda r: httpx.Response(200, text="<html>")))
    with pytest.raises(SearchError, match="non-JSON"):
        search.search("q", 3)


def test_wikipedia_builds_urls_and_strips_snippet_html():
    seen = {}

    def handler(request):
        seen["params"] = dict(request.url.params)
        return httpx.Response(
            200,
            json={
                "query": {
                    "search": [
                        {
                            "title": "Retrieval-augmented generation",
                            "snippet": '<span class="searchmatch">RAG</span> &amp; LLMs',
                        },
                        {"title": "C++ (programming language)", "snippet": "x"},
                        {"title": "Help:Contents", "snippet": "x"},
                        {"title": "Café & Bar?", "snippet": "x"},
                    ]
                }
            },
        )

    results = WikipediaSearch(client=client(handler), sleep=NO_SLEEP).search("rag", 4)
    assert seen["params"]["srsearch"] == "rag"
    assert seen["params"]["srlimit"] == "4"
    assert results[0].url == "https://en.wikipedia.org/wiki/Retrieval-augmented_generation"
    assert results[0].snippet == "RAG & LLMs"
    assert results[1].url == "https://en.wikipedia.org/wiki/C++_(programming_language)"
    # a namespace prefix must stay in the path, not turn into a URL scheme
    assert results[2].url == "https://en.wikipedia.org/wiki/Help:Contents"
    assert results[3].url == "https://en.wikipedia.org/wiki/Caf%C3%A9_%26_Bar%3F"


def test_wikipedia_api_error_and_language_validation():
    search = WikipediaSearch(client=client(lambda r: httpx.Response(200, json={"error": {"info": "bad"}})))
    with pytest.raises(SearchError, match="bad"):
        search.search("q", 1)
    with pytest.raises(ValueError):
        WikipediaSearch(lang="en.evil.com/")


def test_build_search_picks_provider():
    assert isinstance(build_search(Settings()), OfflineSearch)
    assert isinstance(build_search(Settings(search_provider="wikipedia")).inner, WikipediaSearch)
    assert isinstance(build_search(Settings(search_provider="tavily", tavily_api_key="k")).inner, TavilySearch)


def test_rate_limits_are_retried_honouring_retry_after():
    calls, sleeps = [], []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "2"})
        if len(calls) == 2:
            return httpx.Response(503, headers={"retry-after": "120"})  # capped
        return httpx.Response(200, json={"query": {"search": [{"title": "RAG", "snippet": "x"}]}})

    results = WikipediaSearch(client=client(handler), sleep=sleeps.append).search("rag", 1)
    assert len(results) == 1
    assert sleeps == [2.0, 5.0]


def test_connection_errors_are_retried_then_reported():
    sleeps = []

    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(SearchError, match="Tavily request failed: ConnectError"):
        TavilySearch("k", client=client(handler), sleep=sleeps.append).search("q", 1)
    assert sleeps == [0.5, 1.0]  # exponential backoff, three attempts


def test_auth_errors_are_not_retried():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(401)

    with pytest.raises(SearchError, match="rejected the API key"):
        TavilySearch("k", client=client(handler), sleep=NO_SLEEP).search("q", 1)
    assert len(calls) == 1


BUSY = {"error": {"code": "search-too-busy", "info": "Search is currently too busy. Please try again later."}}
FOUND = {"query": {"search": [{"title": "CrewAI", "snippet": "CrewAI is a framework."}]}}


def test_wikipedia_busy_replies_are_retried():
    replies, sleeps = [BUSY, BUSY, FOUND], []
    search = WikipediaSearch(
        client=client(lambda r: httpx.Response(200, json=replies.pop(0))), sleep=sleeps.append
    )
    assert search.search("What is CrewAI?", 1)[0].title == "CrewAI"
    assert sleeps == [0.5, 1.0]


def test_wikipedia_stays_busy_then_reports_it():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=BUSY)

    with pytest.raises(SearchError, match="too busy"):
        WikipediaSearch(client=client(handler), sleep=NO_SLEEP).search("q", 1)
    assert len(calls) == 3


def test_other_wikipedia_errors_are_not_retried():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"error": {"code": "badvalue", "info": "Unrecognized value"}})

    with pytest.raises(SearchError, match="Unrecognized value"):
        WikipediaSearch(client=client(handler), sleep=NO_SLEEP).search("q", 1)
    assert len(calls) == 1


def test_wikipedia_searches_on_content_words():
    from research_agent.search import wikipedia_terms

    assert wikipedia_terms("How do Server-Sent Events work?") == "server-sent events"
    assert wikipedia_terms("What are the limitations of retrieval-augmented generation?") == (
        "limitations retrieval-augmented generation"
    )
    assert wikipedia_terms("What is it?") == "What is it?"  # nothing left: send the question as is

    seen = {}

    def handler(request):
        seen["srsearch"] = request.url.params["srsearch"]
        return httpx.Response(200, json={"query": {"search": []}})

    WikipediaSearch(client=client(handler), sleep=NO_SLEEP).search("How does the WebSocket protocol work?", 3)
    assert seen["srsearch"] == "websocket protocol"
