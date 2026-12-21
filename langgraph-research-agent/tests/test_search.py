from research_agent.search import OfflineSearch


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
