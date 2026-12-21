from research_agent.state import Source, merge_sources, normalize_url


def src(url, qi=0, rank=0, title="t"):
    return Source(url=url, title=title, content="c", query_index=qi, rank=rank)


def test_normalize_url_ignores_scheme_www_fragment_and_trailing_slash():
    assert normalize_url("https://www.Example.com/a/") == "example.com/a"
    assert normalize_url("http://example.com/a#section") == "example.com/a"
    # path case is significant
    assert normalize_url("https://example.com/A") != normalize_url("https://example.com/a")


def test_merge_dedupes_and_keeps_first_by_query_then_rank():
    first = [src("https://a.com/x", qi=1, rank=0, title="later query")]
    second = [src("http://www.a.com/x/", qi=0, rank=2, title="earlier query"), src("https://b.com", qi=0, rank=0)]
    merged = merge_sources(first, second)
    assert [s.url for s in merged] == ["https://b.com", "http://www.a.com/x/"]
    assert merged[1].title == "earlier query"


def test_merge_order_is_independent_of_arrival_order():
    a = [src("https://a.com", qi=0, rank=0)]
    b = [src("https://b.com", qi=1, rank=0)]
    assert merge_sources(a, b) == merge_sources(b, a)


def test_merge_handles_none():
    assert merge_sources(None, None) == []
    assert len(merge_sources(None, [src("https://a.com")])) == 1
