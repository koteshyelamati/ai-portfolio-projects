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

    results = TavilySearch("tvly-key", client=client(handler)).search("langgraph", 3)
    assert seen["auth"] == "Bearer tvly-key"
    assert seen["body"] == {"query": "langgraph", "max_results": 3, "search_depth": "basic"}
    assert [(r.url, r.title) for r in results] == [("https://a.com", "A"), ("https://b.com", "https://b.com")]


@pytest.mark.parametrize(
    "status,message", [(401, "rejected the API key"), (429, "rate limit"), (500, "HTTP 500")]
)
def test_tavily_maps_http_errors(status, message):
    search = TavilySearch("k", client=client(lambda r: httpx.Response(status)))
    with pytest.raises(SearchError, match=message):
        search.search("q", 3)


def test_tavily_network_errors_become_search_errors():
    def handler(request):
        raise httpx.ConnectTimeout("slow", request=request)

    with pytest.raises(SearchError, match="ConnectTimeout"):
        TavilySearch("k", client=client(handler)).search("q", 3)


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

    results = WikipediaSearch(client=client(handler)).search("rag", 4)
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
    assert isinstance(build_search(Settings(search_provider="wikipedia")), WikipediaSearch)
    assert isinstance(build_search(Settings(search_provider="tavily", tavily_api_key="k")), TavilySearch)
