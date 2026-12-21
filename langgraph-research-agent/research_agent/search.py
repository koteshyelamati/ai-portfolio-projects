"""Search providers behind one small interface."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html import unescape
from importlib import resources
from typing import TYPE_CHECKING, Protocol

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
