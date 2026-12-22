"""Checkpointers that let a run pause for plan review and survive a restart.

Every run is a LangGraph thread: its ``run_id`` is the ``thread_id`` and each
completed step is saved, so a run can be read back, approved or resumed later.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from .config import Settings

# State values that are pydantic models. LangGraph 1.3 warns when it deserializes
# types that weren't registered, and a future version will refuse them.
STATE_TYPES = [
    ("research_agent.state", "Source"),
    ("research_agent.state", "Finding"),
    ("research_agent.state", "Critique"),
]


def serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=STATE_TYPES)


def build_checkpointer(settings: Settings) -> BaseCheckpointSaver:
    """A SQLite checkpointer when ``checkpoint_db`` is set, otherwise in-memory."""
    if settings.checkpoint_db is None:
        return InMemorySaver(serde=serializer())
    return sqlite_checkpointer(settings.checkpoint_db)


def sqlite_checkpointer(path: str | Path) -> BaseCheckpointSaver:
    try:
        from langgraph.checkpoint.sqlite import SqliteSaver
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise RuntimeError(
            "RESEARCH_CHECKPOINT_DB needs the langgraph-checkpoint-sqlite package"
        ) from exc
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # FastAPI runs sync endpoints in worker threads; SqliteSaver serialises
    # access to the connection with its own lock.
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")  # readers don't block the writer
    saver = SqliteSaver(conn, serde=serializer())
    saver.setup()
    return saver
