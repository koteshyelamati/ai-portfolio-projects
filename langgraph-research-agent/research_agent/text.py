"""Small text helpers shared by offline search, chunk ranking and the offline LLM."""

from __future__ import annotations

import re

_WORD = re.compile(r"[a-z0-9][a-z0-9\-+.]*[a-z0-9+]|[a-z0-9]")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")

STOPWORDS = frozenset(
    """a an and are as at be been but by can could did do does for from had has have how i if in
    into is it its it's of on or our should so than that the their them then there these they this
    to vs versus was we were what when where which while who why will with would you your about
    compare compared between use used using work works""".split()
)


def keywords(text: str) -> list[str]:
    """Lower-cased content words, in order, stopwords removed."""
    return [w for w in _WORD.findall(text.lower()) if w not in STOPWORDS]


def overlap_score(query_terms: list[str] | set[str], text: str) -> float:
    """Fraction of distinct query terms that appear in ``text``."""
    terms = set(query_terms)
    if not terms:
        return 0.0
    words = set(keywords(text))
    return len(terms & words) / len(terms)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(" ".join(text.split())) if s.strip()]


_FOOTNOTE = re.compile(r"\[(?:\d+|[a-z]|note \d+|citation needed|clarification needed|when\?|who\?)\]", re.IGNORECASE)


def strip_footnotes(text: str) -> str:
    """Remove page footnote markers like ``[12]`` or ``[citation needed]``.

    Fetched pages (Wikipedia especially) are full of them, and they look exactly
    like the agent's own ``[n]`` citations, so a draft copying a sentence would
    cite sources that don't exist.
    """
    return re.sub(r"[ \t]{2,}", " ", _FOOTNOTE.sub("", text))
