import threading
import time
import uuid

import pytest

from research_agent.config import Settings
from research_agent.graph import build_graph
from research_agent.search import (
    ConcurrencyLimitedSearch,
    OfflineSearch,
    SearchError,
    SearchResult,
    WikipediaSearch,
    build_search,
)

from .fakes import ScriptedLLM


def test_bundled_corpus_loads():
    search = OfflineSearch()
    assert len(search.documents) >= 10
    assert all(d.url.startswith("https://") for d in search.documents)


def test_offline_search_ranks_title_matches_first_and_caps_results():
    results = OfflineSearch().search("What is LangGraph?", 2)
    assert len(results) == 2
    assert results[0].title == "LangGraph overview"


def test_offline_search_returns_nothing_for_unrelated_queries():
    assert OfflineSearch().search("medieval falconry", 5) == []


def test_offline_search_with_custom_documents_is_stable_on_ties():
    docs = [
        {"url": "https://a", "title": "A", "content": "rag pipeline"},
        {"url": "https://b", "title": "B", "content": "rag pipeline"},
    ]
    assert [r.url for r in OfflineSearch(docs).search("rag", 5)] == ["https://a", "https://b"]


class SlowSearch:
    """Records how many searches overlap; ``fail`` raises inside the slot."""

    def __init__(self, delay=0.05, fail=frozenset()):
        self.delay, self.fail = delay, fail
        self.lock = threading.Lock()
        self.active = self.peak = 0

    def search(self, query, max_results):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            time.sleep(self.delay)
            if query in self.fail:
                raise SearchError("boom")
            return [SearchResult(f"https://x/{query}", query, f"About {query}.")]
        finally:
            with self.lock:
                self.active -= 1


PLAN = ["q1", "q2", "q3", "q4", "q5"]


def research(search):
    settings = Settings(max_subquestions=5)
    graph = build_graph(ScriptedLLM(plan=PLAN), search, settings)
    config = {"configurable": {"thread_id": uuid.uuid4().hex}, "recursion_limit": 40}
    return graph.invoke({"question": "q"}, config)


def test_parallel_researchers_overlap_without_a_limit():
    inner = SlowSearch()
    research(inner)
    assert inner.peak > 2  # otherwise the next test would pass trivially


def test_limit_caps_parallel_researchers():
    inner = SlowSearch()
    result = research(ConcurrencyLimitedSearch(inner, 2))
    assert inner.peak == 2
    assert len(result["sources"]) == 5


def test_a_failing_search_frees_its_slot():
    limited = ConcurrencyLimitedSearch(SlowSearch(delay=0, fail={"bad"}), 1)
    with pytest.raises(SearchError):
        limited.search("bad", 3)
    assert limited.search("good", 3)[0].url == "https://x/good"  # would block forever if leaked


def test_build_search_limits_network_providers_only():
    wiki = build_search(Settings(search_provider="wikipedia", search_concurrency=3))
    assert isinstance(wiki, ConcurrencyLimitedSearch) and wiki.max_concurrent == 3
    assert isinstance(wiki.inner, WikipediaSearch)
    assert isinstance(build_search(Settings()), OfflineSearch)
    with pytest.raises(ValueError):
        ConcurrencyLimitedSearch(OfflineSearch(), 0)
