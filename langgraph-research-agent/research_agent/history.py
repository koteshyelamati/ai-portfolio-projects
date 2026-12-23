"""Find, page through and delete runs stored in a LangGraph checkpointer.

Each run is a checkpointer thread. Listing threads through ``checkpointer.list``
would deserialize every checkpoint of every run, so the two savers this project
uses are read directly: SQL on SQLite, the storage dict in memory. Any other
saver falls back to ``list``.

Checkpoint ids are uuid6: they sort by creation time as strings and carry their
own timestamp, so first/last activity needs no blob reads.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver

# 100-ns intervals between the UUID epoch (1582-10-15) and the Unix epoch.
_UUID_EPOCH_OFFSET = 0x01B21DD213814000


@dataclass(frozen=True)
class RunRecord:
    run_id: str
    first_checkpoint: str
    last_checkpoint: str

    @property
    def created_at(self) -> datetime:
        return checkpoint_time(self.first_checkpoint)

    @property
    def updated_at(self) -> datetime:
        return checkpoint_time(self.last_checkpoint)


def checkpoint_time(checkpoint_id: str) -> datetime:
    """When a uuid6 checkpoint id was minted (UTC)."""
    value = uuid.UUID(checkpoint_id)
    if value.version != 6:
        raise ValueError(f"not a uuid6 checkpoint id: {checkpoint_id!r}")
    n = value.int
    ticks = ((n >> 80) & 0xFFFFFFFFFFFF) << 12 | ((n >> 64) & 0x0FFF)
    micros = (ticks - _UUID_EPOCH_OFFSET) // 10
    return datetime.fromtimestamp(micros / 1_000_000, tz=timezone.utc)


def checkpoint_id_at(when: datetime) -> str:
    """The smallest uuid6 minted at ``when``: ids below it are strictly older."""
    if when.tzinfo is None:
        raise ValueError("when must be timezone-aware")
    ticks = int(when.timestamp() * 10_000_000) + _UUID_EPOCH_OFFSET
    n = ((ticks >> 12) & 0xFFFFFFFFFFFF) << 80 | (0x6 << 76) | (ticks & 0x0FFF) << 64
    return str(uuid.UUID(int=n))


def is_cursor(value: str) -> bool:
    try:
        return uuid.UUID(value).version == 6
    except ValueError:
        return False


def list_runs(
    checkpointer: BaseCheckpointSaver, limit: int, before: str | None = None
) -> list[RunRecord]:
    """Runs newest first (by last checkpoint), only those last updated before ``before``."""
    if limit < 1:
        return []
    if _is_sqlite(checkpointer):
        return _sqlite_runs(checkpointer, limit, before)
    if isinstance(checkpointer, InMemorySaver):
        records = _memory_runs(checkpointer)
    else:
        records = _generic_runs(checkpointer)
    records = [r for r in records if before is None or r.last_checkpoint < before]
    records.sort(key=lambda r: r.last_checkpoint, reverse=True)
    return records[:limit]


def runs_updated_before(checkpointer: BaseCheckpointSaver, cutoff: datetime) -> list[RunRecord]:
    """Every run whose last checkpoint is older than ``cutoff``."""
    before = checkpoint_id_at(cutoff)
    out: list[RunRecord] = []
    while True:
        page = list_runs(checkpointer, 500, before)
        out.extend(page)
        if len(page) < 500:
            return out
        before = page[-1].last_checkpoint


def delete_runs(checkpointer: BaseCheckpointSaver, run_ids: Iterable[str]) -> int:
    count = 0
    for run_id in run_ids:
        checkpointer.delete_thread(run_id)
        count += 1
    return count


# ------------------------------------------------------------------- per saver
def _is_sqlite(checkpointer: BaseCheckpointSaver) -> bool:
    try:
        from langgraph.checkpoint.sqlite import SqliteSaver
    except ImportError:  # pragma: no cover - optional dependency
        return False
    return isinstance(checkpointer, SqliteSaver)


def _sqlite_runs(checkpointer, limit: int, before: str | None) -> list[RunRecord]:
    # Root namespace only: subgraph checkpoints belong to the same run.
    query = (
        "SELECT thread_id, MIN(checkpoint_id), MAX(checkpoint_id) FROM checkpoints"
        " WHERE checkpoint_ns = '' GROUP BY thread_id"
    )
    params: list = []
    if before is not None:
        query += " HAVING MAX(checkpoint_id) < ?"
        params.append(before)
    query += " ORDER BY MAX(checkpoint_id) DESC LIMIT ?"
    params.append(limit)
    with checkpointer.cursor(transaction=False) as cur:
        cur.execute(query, params)
        rows = cur.fetchall()
    return [RunRecord(thread_id, first, last) for thread_id, first, last in rows]


def _memory_runs(checkpointer: InMemorySaver) -> list[RunRecord]:
    records = []
    for thread_id, namespaces in list(checkpointer.storage.items()):
        ids = list(namespaces.get("", {}))
        if ids:
            records.append(RunRecord(thread_id, min(ids), max(ids)))
    return records


def _generic_runs(checkpointer: BaseCheckpointSaver) -> list[RunRecord]:
    seen: dict[str, list[str]] = {}
    for item in checkpointer.list(None):
        conf = item.config["configurable"]
        if conf.get("checkpoint_ns", ""):
            continue
        seen.setdefault(conf["thread_id"], []).append(conf["checkpoint_id"])
    return [RunRecord(t, min(ids), max(ids)) for t, ids in seen.items()]
