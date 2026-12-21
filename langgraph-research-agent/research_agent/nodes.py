"""Graph nodes: planner, researcher, writer, critic and finalize."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from langgraph.types import Send

from .config import Settings
from .fetch import PageFetcher, best_chunks
from .llm import LLM
from .search import SearchError, SearchProvider
from .state import Finding, ResearchState, ResearchTask, Source

log = logging.getLogger(__name__)

MAX_SOURCE_CHARS = 2000


@dataclass
class Nodes:
    llm: LLM
    search: SearchProvider
    settings: Settings
    fetcher: PageFetcher | None = None

    # ----------------------------------------------------------------- planner
    def planner(self, state: ResearchState) -> dict:
        question = state["question"]
        queries = self.llm.plan(question, self.settings.max_subquestions)
        cleaned: list[str] = []
        for q in queries:
            q = " ".join(str(q).split())[:300]
            if q and q.lower() not in {c.lower() for c in cleaned}:
                cleaned.append(q)
        return {"subquestions": (cleaned or [question])[: self.settings.max_subquestions], "revision": 0}

    def fan_out(self, state: ResearchState, start: int = 0) -> list[Send]:
        """One researcher per sub-question from ``start`` on, run in parallel."""
        return [
            Send("researcher", ResearchTask(question=state["question"], query=q, query_index=i))
            for i, q in enumerate(state["subquestions"]) if i >= start
        ]

    # -------------------------------------------------------------- researcher
    def researcher(self, task: ResearchTask) -> dict:
        query, index = task["query"], task["query_index"]
        try:
            results = self.search.search(query, self.settings.results_per_query)
        except SearchError as exc:
            log.warning("search failed for %r: %s", query, exc)
            finding = Finding(query_index=index, query=query, summary=f"Search failed: {exc}")
            return {"findings": [finding]}

        sources = []
        for rank, result in enumerate(results):
            content = result.snippet
            if self.fetcher is not None:
                page = self.fetcher.fetch(result.url)
                if page:
                    chunks = best_chunks(page, query, k=2)
                    if chunks:
                        content = "\n\n".join(chunks)
            sources.append(
                Source(
                    url=result.url,
                    title=result.title,
                    content=content[:MAX_SOURCE_CHARS],
                    query_index=index,
                    rank=rank,
                )
            )
        summary = self.llm.summarize(query, sources)
        finding = Finding(
            query_index=index, query=query, summary=summary, source_urls=[s.url for s in sources]
        )
        return {"sources": sources, "findings": [finding]}
