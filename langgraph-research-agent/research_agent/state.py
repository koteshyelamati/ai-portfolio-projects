"""Typed graph state shared by the planner, researchers, writer and critic."""

from __future__ import annotations

import operator
from typing import Annotated, TypedDict

from pydantic import BaseModel, Field


class Source(BaseModel):
    """A web page or document a researcher found for one sub-question."""

    url: str
    title: str
    content: str
    query_index: int = 0  # which sub-question found it
    rank: int = 0  # position in that query's results


class Finding(BaseModel):
    """What one researcher learned about one sub-question."""

    query_index: int
    query: str
    summary: str
    source_urls: list[str] = Field(default_factory=list)
    error: str = ""  # why the search failed; empty when it ran (older checkpoints omit it)


class Critique(BaseModel):
    approved: bool
    feedback: str = ""
    issues: list[str] = Field(default_factory=list)
    follow_up_queries: list[str] = Field(default_factory=list)


def merge_sources(existing: list[Source] | None, new: list[Source] | None) -> list[Source]:
    """Reducer for parallel researchers: keep the first copy of each URL.

    Results are ordered by (query_index, rank) so citation numbers don't depend
    on which researcher happened to finish first.
    """
    seen: dict[str, Source] = {}
    for source in sorted([*(existing or []), *(new or [])], key=lambda s: (s.query_index, s.rank)):
        key = normalize_url(source.url)
        if key not in seen:
            seen[key] = source
    return list(seen.values())


def normalize_url(url: str) -> str:
    url = url.strip()
    url = url.split("#", 1)[0]
    if url.endswith("/"):
        url = url[:-1]
    for prefix in ("https://", "http://"):
        if url.lower().startswith(prefix):
            url = url[len(prefix):]
            break
    if url.lower().startswith("www."):
        url = url[4:]
    host, sep, path = url.partition("/")
    return host.lower() + sep + path


class ResearchState(TypedDict, total=False):
    question: str
    review_plan: bool  # pause after planning for a person to approve or edit
    subquestions: list[str]
    sources: Annotated[list[Source], merge_sources]
    findings: Annotated[list[Finding], operator.add]
    draft: str
    stalled: bool  # the latest rewrite came back unchanged
    critique: Critique
    revision: int
    report: str


class ResearchTask(TypedDict):
    """Payload sent to one researcher via ``Send``."""

    question: str
    query: str
    query_index: int
