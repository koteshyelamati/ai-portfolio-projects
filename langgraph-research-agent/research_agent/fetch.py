"""Fetch result pages, turn HTML into text and keep the chunks that matter.

Search snippets are short; when ``RESEARCH_FETCH_PAGES`` is on, researchers read
the page itself and keep only the chunks most relevant to their query, so the
writer sees real evidence without blowing up the prompt.
"""

from __future__ import annotations

import ipaddress
import socket
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import urlsplit

import httpx

from .search import USER_AGENT
from .text import keywords, overlap_score, sentences

SKIP_TAGS = {"script", "style", "noscript", "template", "svg", "nav", "header", "footer", "aside", "form"}
BLOCK_TAGS = {"p", "div", "section", "article", "li", "ul", "ol", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "main", "table"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title_parts.append(data)
        elif not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> tuple[str, str]:
    """Return ``(title, text)``; paragraphs are separated by blank lines."""
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    lines = [" ".join(line.split()) for line in "".join(parser.parts).split("\n")]
    text = "\n\n".join(line for line in lines if line)
    return " ".join("".join(parser.title_parts).split()), text


def chunk_text(text: str, size: int = 1000, overlap: int = 150) -> list[str]:
    """Split into ~``size``-character chunks on sentence boundaries.

    Each chunk starts with the last sentences of the previous one (up to
    ``overlap`` characters) so a fact split across a boundary survives.
    """
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("need size > 0 and 0 <= overlap < size")
    chunks: list[str] = []
    current: list[str] = []
    length = 0
    for sentence in sentences(text):
        if current and length + len(sentence) + 1 > size:
            chunks.append(" ".join(current))
            carry: list[str] = []
            carried = 0
            for prev in reversed(current):
                if carried + len(prev) + 1 > overlap:
                    break
                carry.insert(0, prev)
                carried += len(prev) + 1
            current, length = carry, carried
        # A single sentence longer than ``size`` is hard-split.
        while len(sentence) > size:
            if current:
                chunks.append(" ".join(current))
                current, length = [], 0
            chunks.append(sentence[:size])
            sentence = sentence[size - overlap:]
        current.append(sentence)
        length += len(sentence) + 1
    if current:
        chunks.append(" ".join(current))
    return chunks


def best_chunks(text: str, query: str, k: int = 2, size: int = 1000) -> list[str]:
    """The ``k`` most query-relevant chunks, returned in document order."""
    chunks = chunk_text(text, size=size, overlap=min(150, size // 4))
    terms = keywords(query)
    ranked = sorted(range(len(chunks)), key=lambda i: (-overlap_score(terms, chunks[i]), i))
    keep = sorted(i for i in ranked[:k] if overlap_score(terms, chunks[i]) > 0)
    return [chunks[i] for i in keep]


Resolver = Callable[[str], list[str]]


def _resolve(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def is_public_url(url: str, resolve: Resolver = _resolve) -> bool:
    """Only fetch http(s) URLs whose host resolves to public addresses.

    URLs come from search results, i.e. from the internet, so a result pointing
    at ``localhost`` or a metadata endpoint must not be fetched.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        addresses = resolve(parts.hostname)
    except OSError:
        return False
    if not addresses:
        return False
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
        if not ip.is_global:
            return False
    return True


class PageFetcher:
    MAX_BYTES = 2_000_000

    def __init__(
        self,
        client: httpx.Client | None = None,
        timeout: float = 10.0,
        resolve: Resolver = _resolve,
    ) -> None:
        # Redirects are followed by hand so every hop goes through is_public_url.
        self.client = client or httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT})
        self.resolve = resolve

    def fetch(self, url: str, max_redirects: int = 3) -> str | None:
        """Page text, or ``None`` if it can't or shouldn't be read."""
        for _ in range(max_redirects + 1):
            if not is_public_url(url, self.resolve):
                return None
            try:
                with self.client.stream("GET", url, follow_redirects=False) as response:
                    if response.is_redirect and "location" in response.headers:
                        url = str(response.url.join(response.headers["location"]))
                        continue
                    if response.status_code != 200:
                        return None
                    content_type = response.headers.get("content-type", "")
                    if not content_type.startswith(("text/html", "text/plain", "application/xhtml")):
                        return None
                    body = b""
                    for piece in response.iter_bytes():
                        body += piece
                        if len(body) > self.MAX_BYTES:
                            break
                    text = body[: self.MAX_BYTES].decode(response.encoding or "utf-8", errors="replace")
            except httpx.HTTPError:
                return None
            if content_type.startswith("text/plain"):
                return text
            return html_to_text(text)[1]
        return None
