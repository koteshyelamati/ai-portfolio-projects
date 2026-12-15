"""Embedding providers: an offline hashing embedder and optional OpenAI."""

from __future__ import annotations

import hashlib
import math
import re

from langchain_core.embeddings import Embeddings

from app.config import Settings

_TOKEN = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    "a an and are as at be by do does for from has have how i in is it of on or "
    "that the this to was what when where which who why will with you your".split()
)


def stem(token: str) -> str:
    """Very light suffix stripping so 'takes'/'take' and 'refunds'/'refund' match."""
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 5 and token.endswith("ing"):
        return token[:-3]
    if len(token) > 4 and token.endswith("ed"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def tokenize(text: str) -> list[str]:
    """Lowercase, stemmed word tokens with common stopwords removed."""
    return [stem(t) for t in _TOKEN.findall(text.lower()) if t not in _STOPWORDS]


class HashingEmbeddings(Embeddings):
    """Deterministic bag-of-words embedding using the hashing trick.

    Unigrams and bigrams are hashed (with a sign bit) into a fixed-size vector,
    weighted by log term frequency, then L2-normalised so cosine similarity
    reflects lexical overlap. No network or API key required, which keeps tests
    and local demos fully offline.
    """

    def __init__(self, dim: int = 512) -> None:
        if dim <= 0:
            raise ValueError("dim must be positive")
        self.dim = dim

    def _bucket(self, feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
        value = int.from_bytes(digest, "big")
        return value % self.dim, 1.0 if (value >> 63) & 1 else -1.0

    def _embed(self, text: str) -> list[float]:
        tokens = tokenize(text)
        features = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:])]
        counts: dict[str, int] = {}
        for feature in features:
            counts[feature] = counts.get(feature, 0) + 1
        vector = [0.0] * self.dim
        for feature, count in counts.items():
            index, sign = self._bucket(feature)
            vector[index] += sign * (1.0 + math.log(count))
        norm = math.sqrt(sum(v * v for v in vector))
        return [v / norm for v in vector] if norm else vector

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


def build_embeddings(settings: Settings) -> Embeddings:
    """Use OpenAI embeddings when an API key is configured, else the offline embedder."""
    if settings.use_openai:
        try:
            from langchain_openai import OpenAIEmbeddings
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise RuntimeError(
                "OPENAI_API_KEY is set but langchain-openai is not installed"
            ) from exc
        return OpenAIEmbeddings(model=settings.embedding_model, api_key=settings.openai_api_key)
    return HashingEmbeddings(dim=settings.embedding_dim)
