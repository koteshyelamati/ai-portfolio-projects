"""Environment-driven settings for the research agent."""

from __future__ import annotations

import os
from dataclasses import dataclass

LLM_PROVIDERS = ("offline", "openai")
SEARCH_PROVIDERS = ("offline", "tavily", "wikipedia")


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


def _optional_int_env(name: str) -> int | None:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return None
    return _int_env(name, 0)


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    value = raw.strip().lower()
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be a boolean (true/false), got {raw!r}")


@dataclass(frozen=True)
class Settings:
    llm_provider: str = "offline"
    search_provider: str = "offline"
    chat_model: str = "gpt-4o-mini"
    openai_api_key: str | None = None
    tavily_api_key: str | None = None
    max_subquestions: int = 3
    results_per_query: int = 3
    max_revisions: int = 2
    fetch_pages: bool = False
    http_timeout: float = 10.0
    search_concurrency: int = 2  # searches in flight at once per process, across parallel researchers
    checkpoint_db: str | None = None  # SQLite file for run checkpoints; in-memory when None
    review_plan: bool = False  # default for runs that don't say whether to pause for plan review
    run_retention_days: int | None = None  # prune runs idle this long at startup; keep forever when None
    web_dir: str | None = None  # built web UI (web/dist) for the API to serve at /

    def __post_init__(self) -> None:
        if self.llm_provider not in LLM_PROVIDERS:
            raise ValueError(f"llm_provider must be one of {LLM_PROVIDERS}, got {self.llm_provider!r}")
        if self.search_provider not in SEARCH_PROVIDERS:
            raise ValueError(
                f"search_provider must be one of {SEARCH_PROVIDERS}, got {self.search_provider!r}"
            )
        if not 1 <= self.max_subquestions <= 8:
            raise ValueError("max_subquestions must be between 1 and 8")
        if not 1 <= self.results_per_query <= 10:
            raise ValueError("results_per_query must be between 1 and 10")
        if not 0 <= self.max_revisions <= 5:
            raise ValueError("max_revisions must be between 0 and 5")
        if not 1 <= self.search_concurrency <= 8:
            raise ValueError("search_concurrency must be between 1 and 8")
        if self.run_retention_days is not None and not 1 <= self.run_retention_days <= 3650:
            raise ValueError("run_retention_days must be between 1 and 3650")
        if self.http_timeout <= 0:
            raise ValueError("http_timeout must be positive")
        if self.checkpoint_db is not None and not self.checkpoint_db.strip():
            raise ValueError("checkpoint_db must be a file path or None")
        if self.llm_provider == "openai" and not self.openai_api_key:
            raise ValueError("RESEARCH_LLM=openai needs OPENAI_API_KEY")
        if self.search_provider == "tavily" and not self.tavily_api_key:
            raise ValueError("RESEARCH_SEARCH=tavily needs TAVILY_API_KEY")

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            llm_provider=os.getenv("RESEARCH_LLM", "offline").strip().lower(),
            search_provider=os.getenv("RESEARCH_SEARCH", "offline").strip().lower(),
            chat_model=os.getenv("RESEARCH_CHAT_MODEL", "gpt-4o-mini"),
            openai_api_key=os.getenv("OPENAI_API_KEY") or None,
            tavily_api_key=os.getenv("TAVILY_API_KEY") or None,
            max_subquestions=_int_env("RESEARCH_MAX_SUBQUESTIONS", 3),
            results_per_query=_int_env("RESEARCH_RESULTS_PER_QUERY", 3),
            max_revisions=_int_env("RESEARCH_MAX_REVISIONS", 2),
            fetch_pages=_bool_env("RESEARCH_FETCH_PAGES", False),
            search_concurrency=_int_env("RESEARCH_SEARCH_CONCURRENCY", 2),
            checkpoint_db=(os.getenv("RESEARCH_CHECKPOINT_DB") or "").strip() or None,
            review_plan=_bool_env("RESEARCH_REVIEW_PLAN", False),
            run_retention_days=_optional_int_env("RESEARCH_RUN_RETENTION_DAYS"),
            web_dir=(os.getenv("RESEARCH_WEB_DIR") or "").strip() or None,
        )
