import httpx
import pytest

from research_agent.fetch import PageFetcher, best_chunks, chunk_text, html_to_text, is_public_url

PUBLIC = lambda host: ["93.184.215.14"]  # noqa: E731


def test_html_to_text_drops_boilerplate_and_keeps_paragraphs():
    html = """<html><head><title> LangGraph  docs </title><style>p{}</style></head>
    <body><nav>Home | Docs</nav><h1>Graphs</h1><p>Nodes update <b>state</b>.</p>
    <script>alert(1)</script><p>Edges route&nbsp;work &amp; loops.</p><footer>(c)</footer></body></html>"""
    title, text = html_to_text(html)
    assert title == "LangGraph docs"
    assert text == "Graphs\n\nNodes update state.\n\nEdges route work & loops."


def test_chunk_text_respects_size_and_overlaps():
    text = " ".join(f"Sentence number {i} is here." for i in range(40))
    chunks = chunk_text(text, size=200, overlap=60)
    assert len(chunks) > 3
    assert all(len(c) <= 200 for c in chunks)
    # the end of each chunk reappears at the start of the next
    for a, b in zip(chunks, chunks[1:]):
        assert a.split(". ")[-1].rstrip(".") in b


def test_chunk_text_hard_splits_a_giant_sentence():
    chunks = chunk_text("x" * 450, size=200, overlap=50)
    assert all(len(c) <= 200 for c in chunks)
    assert "".join(c[:150] for c in chunks[:-1]) + chunks[-1] == "x" * 450


def test_chunk_text_validates_arguments():
    with pytest.raises(ValueError):
        chunk_text("a", size=10, overlap=10)


def test_best_chunks_returns_relevant_chunks_in_document_order():
    text = ("Cats sleep a lot. " * 10) + ("LangGraph checkpointers persist state. " * 3) + ("Dogs bark. " * 10) + "LangGraph state graph."
    picked = best_chunks(text, "LangGraph state checkpointers", k=2, size=120)
    assert len(picked) == 2
    assert all("LangGraph" in c for c in picked)
    assert text.index(picked[0][:30]) < text.rindex(picked[1][-20:])
    assert best_chunks(text, "quantum", k=2, size=120) == []


@pytest.mark.parametrize(
    "url,addresses,ok",
    [
        ("https://example.com/a", ["93.184.215.14"], True),
        ("ftp://example.com/a", ["93.184.215.14"], False),
        ("http://localhost/", ["127.0.0.1"], False),
        ("http://metadata/", ["169.254.169.254"], False),
        ("http://intranet/", ["10.0.0.5"], False),
        ("http://v6/", ["::1"], False),
        ("http://mixed/", ["93.184.215.14", "192.168.1.1"], False),
        ("http://nothing/", [], False),
    ],
)
def test_is_public_url(url, addresses, ok):
    assert is_public_url(url, lambda host: addresses) is ok


def test_is_public_url_handles_dns_failure():
    def boom(host):
        raise OSError("nxdomain")

    assert is_public_url("https://nope.invalid", boom) is False


def fetcher(handler, resolve=PUBLIC):
    return PageFetcher(client=httpx.Client(transport=httpx.MockTransport(handler)), resolve=resolve)


def test_fetch_html_and_plain_text():
    def handler(request):
        if request.url.path == "/plain":
            return httpx.Response(200, text="just text", headers={"content-type": "text/plain"})
        return httpx.Response(200, html="<p>Hello</p><p>World</p>")

    assert fetcher(handler).fetch("https://example.com/page") == "Hello\n\nWorld"
    assert fetcher(handler).fetch("https://example.com/plain") == "just text"


def test_fetch_skips_non_text_errors_and_network_failures():
    def handler(request):
        if request.url.path == "/pdf":
            return httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
        if request.url.path == "/down":
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(404)

    f = fetcher(handler)
    assert f.fetch("https://example.com/pdf") is None
    assert f.fetch("https://example.com/missing") is None
    assert f.fetch("https://example.com/down") is None


def test_fetch_checks_every_redirect_hop():
    def handler(request):
        if request.url.host == "example.com":
            return httpx.Response(302, headers={"location": "http://internal.test/secret"})
        return httpx.Response(200, html="<p>secret</p>")

    resolve = lambda host: ["10.0.0.1"] if host == "internal.test" else ["93.184.215.14"]  # noqa: E731
    assert fetcher(handler, resolve).fetch("https://example.com/r") is None


def test_fetch_follows_public_redirects_up_to_a_limit():
    def handler(request):
        n = int(request.url.path.strip("/") or 0)
        if n < 5:
            return httpx.Response(301, headers={"location": f"/{n + 1}"})
        return httpx.Response(200, html="<p>done</p>")

    assert fetcher(handler).fetch("https://example.com/2") == "done"
    assert fetcher(handler).fetch("https://example.com/0") is None


def test_fetch_truncates_huge_pages():
    big = "<p>" + "a" * (PageFetcher.MAX_BYTES + 5000) + "</p>"
    text = fetcher(lambda r: httpx.Response(200, html=big)).fetch("https://example.com")
    assert text is not None and len(text) <= PageFetcher.MAX_BYTES
