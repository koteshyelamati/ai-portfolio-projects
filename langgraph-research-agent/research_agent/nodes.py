"""Graph nodes: planner, researcher, writer, critic and finalize."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from langgraph.types import Send, interrupt

from .config import Settings
from .fetch import PageFetcher, best_chunks
from .llm import LLM
from .search import SearchError, SearchProvider
from .text import strip_footnotes
from .state import Critique, Finding, ResearchState, ResearchTask, Source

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
        cleaned = clean_queries(queries, self.settings.max_subquestions)
        return {"subquestions": cleaned or [question], "revision": 0}

    # ------------------------------------------------------------- review_plan
    def review_plan(self, state: ResearchState) -> dict:
        """Pause for a person to approve or edit the plan, if this run asked for it.

        A separate node from the planner on purpose: resuming re-executes the
        interrupted node from the top, and this one makes no LLM call.
        """
        if not state.get("review_plan", self.settings.review_plan):
            return {}
        decision = interrupt({"question": state["question"], "subquestions": state["subquestions"]})
        return {"subquestions": apply_plan_decision(decision, state["subquestions"], self.settings.max_subquestions)}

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
            finding = Finding(
                query_index=index, query=query, summary=f"Search failed: {exc}", error=str(exc)
            )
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
                    content=strip_footnotes(content)[:MAX_SOURCE_CHARS],
                    query_index=index,
                    rank=rank,
                )
            )
        summary = self.llm.summarize(query, sources)
        finding = Finding(
            query_index=index, query=query, summary=summary, source_urls=[s.url for s in sources]
        )
        return {"sources": sources, "findings": [finding]}

    # ------------------------------------------------------------------ writer
    def writer(self, state: ResearchState) -> dict:
        critique = state.get("critique")
        feedback = critique.feedback if critique and not critique.approved else ""
        draft = self.llm.write(
            state["question"], state.get("findings", []), state.get("sources", []), feedback
        )
        draft = draft.strip()
        revision = state.get("revision", 0) + 1
        # The same text again after feedback means rewriting isn't converging
        # (e.g. nothing relevant was found); the router stops instead of looping.
        stalled = revision > 1 and draft == state.get("draft", "")
        return {"draft": draft, "revision": revision, "stalled": stalled}

    # ------------------------------------------------------------------ critic
    def critic(self, state: ResearchState) -> dict:
        draft, sources = state.get("draft", ""), state.get("sources", [])
        if not sources:
            # Rewriting can't add evidence; stop instead of spending revisions.
            return {"critique": Critique(approved=False, feedback="No sources were found for this question.")}
        issues = check_citations(draft, len(sources))
        if issues:
            # Mechanical problems are fixed by the writer; no need to spend an LLM call.
            critique = Critique(approved=False, feedback=" ".join(issues), issues=issues)
            return {"critique": critique}
        critique = self.llm.review(state["question"], draft, sources)
        searched = {q.lower() for q in state.get("subquestions", [])}
        follow_ups = []
        for q in critique.follow_up_queries:
            q = " ".join(q.split())[:300]
            if q and q.lower() not in searched:
                searched.add(q.lower())
                follow_ups.append(q)
        critique = critique.model_copy(update={"follow_up_queries": follow_ups})
        update: dict = {"critique": critique}
        if not critique.approved and follow_ups:
            update["subquestions"] = [*state.get("subquestions", []), *follow_ups]
        return update

    def route_after_critic(self, state: ResearchState):
        critique = state["critique"]
        if (
            critique.approved
            or not state.get("sources")
            or state.get("revision", 0) > self.settings.max_revisions
        ):
            return "finalize"
        if state.get("stalled") and not critique.follow_up_queries:
            return "finalize"  # only new sources could change the next draft
        if critique.follow_up_queries:
            already = len(state["subquestions"]) - len(critique.follow_up_queries)
            return self.fan_out(state, start=already)
        return "writer"

    # ---------------------------------------------------------------- finalize
    def finalize(self, state: ResearchState) -> dict:
        draft, sources = state.get("draft", ""), state.get("sources", [])
        cited = cited_numbers(draft)
        lines = [draft]
        critique = state.get("critique")
        if critique and not critique.approved:
            lines.append(
                f"_Note: the reviewer was not satisfied after {state.get('revision', 0)} draft(s): "
                f"{critique.feedback or 'no details'}_"
            )
        listed = [(i, s) for i, s in enumerate(sources, start=1) if i in cited]
        if listed:
            lines.append("## Sources\n\n" + "\n".join(f"[{i}] {s.title} — {s.url}" for i, s in listed))
        return {"report": "\n\n".join(lines)}


class PlanDecisionError(ValueError):
    """A plan review answer that can't be applied."""


def clean_queries(queries, cap: int) -> list[str]:
    """Collapse whitespace, trim, drop blanks and case-insensitive repeats, cap the count."""
    cleaned: list[str] = []
    for q in queries:
        q = " ".join(str(q).split())[:300]
        if q and q.lower() not in {c.lower() for c in cleaned}:
            cleaned.append(q)
    return cleaned[:cap]


def apply_plan_decision(decision, planned: list[str], cap: int) -> list[str]:
    """``{"approve": true}`` keeps the plan; ``{"subquestions": [...]}`` replaces it."""
    if not isinstance(decision, dict):
        raise PlanDecisionError("plan decision must be an object")
    edited = decision.get("subquestions")
    if edited is None:
        if decision.get("approve") is True:
            return planned
        raise PlanDecisionError('send {"approve": true} or {"subquestions": [...]}')
    if not isinstance(edited, list) or not all(isinstance(q, str) for q in edited):
        raise PlanDecisionError("subquestions must be a list of strings")
    cleaned = clean_queries(edited, cap)
    if not cleaned:
        raise PlanDecisionError("subquestions must contain at least one non-empty question")
    return cleaned


_CITATION = re.compile(r"\[(\d+)\]")


def cited_numbers(text: str) -> set[int]:
    return {int(n) for n in _CITATION.findall(text)}


def check_citations(draft: str, source_count: int) -> list[str]:
    """Mechanical checks the critic runs before asking the LLM anything."""
    if not draft.strip():
        return ["The draft is empty."]
    issues = []
    unknown = sorted(n for n in cited_numbers(draft) if not 1 <= n <= source_count)
    if unknown:
        listed = ", ".join(f"[{n}]" for n in unknown)
        issues.append(f"Citations {listed} don't match any source (valid: [1]–[{source_count}]).")
    uncited = 0
    for paragraph in re.split(r"\n\s*\n", draft):
        text = paragraph.strip()
        if not text or text.startswith("#") or len(text.split()) < 8:
            continue  # headings and short lines don't need citations
        if not _CITATION.search(text):
            uncited += 1
    if uncited:
        issues.append(f"{uncited} paragraph(s) have no citation; cite every claim with [n].")
    return issues
