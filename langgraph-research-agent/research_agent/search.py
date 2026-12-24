"""Search providers behind one small interface."""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from html import unescape
from importlib import resources
from typing import TYPE_CHECKING, Callable, Protocol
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


RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRY_DELAY = 5.0


def _retry_delay(response: httpx.Response | None, attempt: int) -> float:
    if response is not None:
        raw = response.headers.get("retry-after", "")
        try:
            return min(max(float(raw), 0.0), MAX_RETRY_DELAY)
        except ValueError:
            pass  # HTTP-date or missing: fall back to backoff
    return min(0.5 * 2**attempt, MAX_RETRY_DELAY)


def send_with_retry(
    send: Callable[[], httpx.Response],
    provider: str,
    attempts: int = 3,
    sleep: Callable[[float], None] = time.sleep,
) -> httpx.Response:
    """Retry rate limits, 5xx and connection errors with capped backoff.

    Parallel researchers hit the same provider at once, and free APIs such as
    Wikipedia answer bursts with 429s, so one retry usually rescues the query.
    """
    for attempt in range(attempts):
        last = attempt == attempts - 1
        try:
            response = send()
        except httpx.TransportError as exc:
            if last:
                raise SearchError(f"{provider} request failed: {exc.__class__.__name__}") from exc
            sleep(_retry_delay(None, attempt))
            continue
        except httpx.HTTPError as exc:
            raise SearchError(f"{provider} request failed: {exc.__class__.__name__}") from exc
        if response.status_code in RETRY_STATUSES and not last:
            sleep(_retry_delay(response, attempt))
            continue
        return response
    raise AssertionError("unreachable")  # pragma: no cover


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

    def __init__(
        self,
        api_key: str,
        client: httpx.Client | None = None,
        timeout: float = 10.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key:
            raise ValueError("Tavily needs an API key")
        self.api_key = api_key
        self.sleep = sleep
        self.client = client or httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT})

    def search(self, query: str, max_results: int) -> list[SearchResult]:
        response = send_with_retry(
            lambda: self.client.post(
                self.URL,
                json={"query": query, "max_results": max_results, "search_depth": "basic"},
                headers={"Authorization": f"Bearer {self.api_key}"},
            ),
            "Tavily",
            sleep=self.sleep,
        )
        data = _get_json(response, "Tavily")
        results = []
        for item in data.get("results") or []:
            url, content = item.get("url"), item.get("content")
            if url and content:
                results.append(SearchResult(url, item.get("title") or url, content))
        return results[:max_results]


WIKI_BUSY_CODES = {"search-too-busy", "maxlag", "ratelimited"}
WIKI_BUSY_ATTEMPTS = 3


def wikipedia_terms(query: str) -> str:
    """The content words of a question, for MediaWiki full-text search.

    CirrusSearch matches every word, so "How do server-sent events work?" ranks
    pages that happen to mention "how", "do" and "work" above the article on
    server-sent events; the bare terms find the article.
    """
    return " ".join(keywords(query)) or query.strip()


class WikipediaSearch:
    """MediaWiki full-text search; no API key needed."""

    def __init__(
        self,
        client: httpx.Client | None = None,
        lang: str = "en",
        timeout: float = 10.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not re.fullmatch(r"[a-z]{2,3}(-[a-z]+)?", lang):
            raise ValueError(f"invalid Wikipedia language code {lang!r}")
        self.base = f"https://{lang}.wikipedia.org"
        self.sleep = sleep
        self.client = client or httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT})

    def search(self, query: str, max_results: int) -> list[SearchResult]:
        params = {
            "action": "query",
            "list": "search",
            "srsearch": wikipedia_terms(query),
            "srlimit": max_results,
            "format": "json",
            "utf8": 1,
        }
        for attempt in range(WIKI_BUSY_ATTEMPTS):
            response = send_with_retry(
                lambda: self.client.get(f"{self.base}/w/api.php", params=params), "Wikipedia", sleep=self.sleep
            )
            data = _get_json(response, "Wikipedia")
            error = data.get("error")
            if not isinstance(error, dict):
                break
            # MediaWiki reports overload as HTTP 200 with an error code, so the
            # status-based retries above never see it.
            if error.get("code") in WIKI_BUSY_CODES and attempt < WIKI_BUSY_ATTEMPTS - 1:
                self.sleep(_retry_delay(response, attempt))
                continue
            raise SearchError(f"Wikipedia error: {error.get('info', 'unknown')}")
        results = []
        for item in (data.get("query") or {}).get("search") or []:
            title = item.get("title")
            if not title:
                continue
            url = f"{self.base}/wiki/{quote(title.replace(' ', '_'), safe=WIKI_SAFE)}"
            snippet = unescape(_TAG.sub("", item.get("snippet") or ""))
            results.append(SearchResult(url, title, snippet))
        return results[:max_results]


class ConcurrencyLimitedSearch:
    """Let at most ``max_concurrent`` searches reach the provider at once.

    LangGraph runs parallel researchers in a thread pool, so N sub-questions
    become N simultaneous requests. Free APIs answer that burst with 429s; the
    slot is held through retries too, so backing off doesn't let others pile in.
    One instance is shared by every run in the process.
    """

    def __init__(self, inner: SearchProvider, max_concurrent: int) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be at least 1")
        self.inner = inner
        self.max_concurrent = max_concurrent
        self._slots = threading.BoundedSemaphore(max_concurrent)

    def search(self, query: str, max_results: int) -> list[SearchResult]:
        with self._slots:
            return self.inner.search(query, max_results)


def build_search(settings: "Settings") -> SearchProvider:
    if settings.search_provider == "tavily":
        provider: SearchProvider = TavilySearch(settings.tavily_api_key or "", timeout=settings.http_timeout)
    elif settings.search_provider == "wikipedia":
        provider = WikipediaSearch(timeout=settings.http_timeout)
    else:
        return OfflineSearch()  # in-process, nothing to protect
    return ConcurrencyLimitedSearch(provider, settings.search_concurrency)
