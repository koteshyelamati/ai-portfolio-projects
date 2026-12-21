"""Search providers behind one small interface."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html import unescape
from importlib import resources
from typing import TYPE_CHECKING, Protocol
from urllib.parse import quote

import httpx

from .text import keywords, overlap_score

if TYPE_CHECKING:
    from .config import Settings


@dataclass(frozen=True)
class SearchResult:
    url: str
    title: str
    snippet: str


class SearchError(RuntimeError):
    """A provider failed in a way the caller can report (network, auth, bad reply)."""


class SearchProvider(Protocol):
    def search(self, query: str, max_results: int) -> list[SearchResult]: ...


class OfflineSearch:
    """Keyword search over a bundled corpus, so the agent runs with no network."""

    def __init__(self, documents: list[dict] | None = None) -> None:
        if documents is None:
            raw = resources.files("research_agent").joinpath("data/corpus.json").read_text("utf-8")
            documents = json.loads(raw)
        self.documents = [SearchResult(d["url"], d["title"], d["content"]) for d in documents]

    def search(self, query: str, max_results: int) -> list[SearchResult]:
        terms = keywords(query)
        scored = []
        for order, doc in enumerate(self.documents):
            # Title matches count double: a page *about* the term beats a passing mention.
            score = overlap_score(terms, doc.snippet) + 2 * overlap_score(terms, doc.title)
            if score > 0:
                scored.append((-score, order, doc))
        scored.sort()
        return [doc for _, _, doc in scored[:max_results]]


USER_AGENT = "langgraph-research-agent/0.1 (+https://github.com/koteshyelamati/ai-portfolio-projects)"
_TAG = re.compile(r"<[^>]+>")
# Characters MediaWiki leaves unescaped in article paths.
WIKI_SAFE = "()_,:;!*'+-.~/@$"


def _get_json(response: httpx.Response, provider: str) -> dict:
    if response.status_code in (401, 403):
        raise SearchError(f"{provider} rejected the API key (HTTP {response.status_code})")
    if response.status_code == 429:
        raise SearchError(f"{provider} rate limit reached (HTTP 429)")
    if response.status_code >= 400:
        raise SearchError(f"{provider} search failed (HTTP {response.status_code})")
    try:
        data = response.json()
    except ValueError as exc:
        raise SearchError(f"{provider} returned a non-JSON reply") from exc
    if not isinstance(data, dict):
        raise SearchError(f"{provider} returned an unexpected reply")
    return data


class TavilySearch:
    URL = "https://api.tavily.com/search"

    def __init__(self, api_key: str, client: httpx.Client | None = None, timeout: float = 10.0) -> None:
        if not api_key:
            raise ValueError("Tavily needs an API key")
        self.api_key = api_key
        self.client = client or httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT})

    def search(self, query: str, max_results: int) -> list[SearchResult]:
        try:
            response = self.client.post(
                self.URL,
                json={"query": query, "max_results": max_results, "search_depth": "basic"},
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
        except httpx.HTTPError as exc:
            raise SearchError(f"Tavily request failed: {exc.__class__.__name__}") from exc
        data = _get_json(response, "Tavily")
        results = []
        for item in data.get("results") or []:
            url, content = item.get("url"), item.get("content")
            if url and content:
                results.append(SearchResult(url, item.get("title") or url, content))
        return results[:max_results]


class WikipediaSearch:
    """MediaWiki full-text search; no API key needed."""

    def __init__(self, client: httpx.Client | None = None, lang: str = "en", timeout: float = 10.0) -> None:
        if not re.fullmatch(r"[a-z]{2,3}(-[a-z]+)?", lang):
            raise ValueError(f"invalid Wikipedia language code {lang!r}")
        self.base = f"https://{lang}.wikipedia.org"
        self.client = client or httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT})

    def search(self, query: str, max_results: int) -> list[SearchResult]:
        params = {
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srlimit": max_results,
            "format": "json",
            "utf8": 1,
        }
        try:
            response = self.client.get(f"{self.base}/w/api.php", params=params)
        except httpx.HTTPError as exc:
            raise SearchError(f"Wikipedia request failed: {exc.__class__.__name__}") from exc
        data = _get_json(response, "Wikipedia")
        if "error" in data:
            raise SearchError(f"Wikipedia error: {data['error'].get('info', 'unknown')}")
        results = []
        for item in (data.get("query") or {}).get("search") or []:
            title = item.get("title")
            if not title:
                continue
            url = f"{self.base}/wiki/{quote(title.replace(' ', '_'), safe=WIKI_SAFE)}"
            snippet = unescape(_TAG.sub("", item.get("snippet") or ""))
            results.append(SearchResult(url, title, snippet))
        return results[:max_results]


def build_search(settings: "Settings") -> SearchProvider:
    if settings.search_provider == "tavily":
        return TavilySearch(settings.tavily_api_key or "", timeout=settings.http_timeout)
    if settings.search_provider == "wikipedia":
        return WikipediaSearch(timeout=settings.http_timeout)
    return OfflineSearch()
