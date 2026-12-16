"""Environment-driven settings for the RAG chatbot."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number, got {raw!r}") from exc


@dataclass(frozen=True)
class Settings:
    chunk_size: int = 800
    chunk_overlap: int = 120
    top_k: int = 4
    min_score: float = 0.05
    store_path: str | None = "data/store.json"
    openai_api_key: str | None = None
    chat_model: str = "gpt-4o-mini"
    embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = field(default=1024)

    def __post_init__(self) -> None:
        if self.chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        if not 0 <= self.chunk_overlap < self.chunk_size:
            raise ValueError("chunk_overlap must be >= 0 and smaller than chunk_size")
        if self.top_k <= 0:
            raise ValueError("top_k must be positive")
        if not 0.0 <= self.min_score < 1.0:
            raise ValueError("min_score must be >= 0 and < 1")

    @property
    def use_openai(self) -> bool:
        return bool(self.openai_api_key)

    @classmethod
    def from_env(cls) -> "Settings":
        store_path = os.getenv("RAG_STORE_PATH", "data/store.json").strip()
        return cls(
            chunk_size=_int_env("RAG_CHUNK_SIZE", 800),
            chunk_overlap=_int_env("RAG_CHUNK_OVERLAP", 120),
            top_k=_int_env("RAG_TOP_K", 4),
            min_score=_float_env("RAG_MIN_SCORE", 0.05),
            store_path=store_path or None,
            openai_api_key=os.getenv("OPENAI_API_KEY") or None,
            chat_model=os.getenv("RAG_CHAT_MODEL", "gpt-4o-mini"),
            embedding_model=os.getenv("RAG_EMBEDDING_MODEL", "text-embedding-3-small"),
        )
