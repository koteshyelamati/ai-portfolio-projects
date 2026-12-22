"""Test doubles shared across graph tests."""

from __future__ import annotations

from research_agent.llm import OfflineLLM
from research_agent.search import SearchError, SearchResult
from research_agent.state import Critique


class FakeSearch:
    def __init__(self, results: dict[str, list[SearchResult]] | None = None, fail: set[str] = frozenset()):
        self.results = results or {}
        self.fail = fail
        self.calls: list[str] = []

    def search(self, query, max_results):
        self.calls.append(query)
        if query in self.fail:
            raise SearchError("rate limit reached (HTTP 429)")
        return self.results.get(query, [])[:max_results]


class ScriptedLLM(OfflineLLM):
    """Offline LLM whose drafts and reviews can be scripted per call."""

    def __init__(self, plan=None, drafts=None, reviews=None):
        self._plan = plan
        self.drafts = list(drafts or [])
        self.reviews = list(reviews or [])
        self.write_calls: list[str] = []
        self.review_calls = 0

    def plan(self, question, max_subquestions):
        if self._plan is not None:
            return list(self._plan)  # uncapped, so the node's own cap is tested
        return super().plan(question, max_subquestions)

    def write(self, question, findings, sources, feedback=""):
        self.write_calls.append(feedback)
        if self.drafts:
            return self.drafts.pop(0)
        return super().write(question, findings, sources, feedback)

    def review(self, question, draft, sources):
        self.review_calls += 1
        if self.reviews:
            return self.reviews.pop(0)
        return Critique(approved=True)


class FlakyWriterLLM(ScriptedLLM):
    """Fails the first draft, as if the model API or the process went away mid-run."""

    failures = 1

    def write(self, *args, **kwargs):
        if self.failures:
            self.failures -= 1
            raise ConnectionError("model API went away")
        return super().write(*args, **kwargs)
