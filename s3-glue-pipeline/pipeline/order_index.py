"""A small ``order_id → dt`` index kept next to the curated data.

When a correction moves an order to another UTC day, the job needs to know which
partition holds the stored copy so it can take it out. Scanning every partition
would get slower each day, so the job keeps this index instead:

    _index/orders/shard=00.json … shard=ff.json     {"A-1001": "2026-12-24", …}

An order's shard is the first two hex digits of the SHA-1 of its id, so a run
reads and rewrites only the shards its orders fall in. The index is a hint, not
the source of truth: the job always checks the stored partition before removing
anything, and ``rebuild`` recreates it from the partitions.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from typing import Iterable, Mapping

from botocore.exceptions import ClientError

from . import storage

SHARD_HEX_DIGITS = 2  # 256 shards


def shard_of(order_id: str) -> str:
    return hashlib.sha1(order_id.encode()).hexdigest()[:SHARD_HEX_DIGITS]


def shard_key(prefix: str, shard: str) -> str:
    return storage.join_key(prefix, f"shard={shard}.json")


def read_shard(s3, bucket: str, prefix: str, shard: str) -> dict[str, str]:
    try:
        body = s3.get_object(Bucket=bucket, Key=shard_key(prefix, shard))["Body"].read()
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
            return {}
        raise
    data = json.loads(body)
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ValueError(f"index shard {shard_key(prefix, shard)} is not an object of id → date")
    return data


class OrderIndex:
    """The shards a run has loaded, and the entries it changed."""

    def __init__(self, shards: Mapping[str, dict[str, str]]):
        self._shards = {s: dict(entries) for s, entries in shards.items()}
        self._dirty: set[str] = set()

    @classmethod
    def load(cls, s3, bucket: str, prefix: str, order_ids: Iterable[str]) -> "OrderIndex":
        shards = sorted({shard_of(i) for i in order_ids})
        return cls({s: read_shard(s3, bucket, prefix, s) for s in shards})

    def get(self, order_id: str) -> date | None:
        value = self._shards.get(shard_of(order_id), {}).get(order_id)
        return date.fromisoformat(value) if value else None

    def set(self, order_id: str, day: date) -> None:
        shard = shard_of(order_id)
        if shard not in self._shards:
            raise KeyError(f"shard {shard} for {order_id!r} was not loaded")
        if self._shards[shard].get(order_id) != day.isoformat():
            self._shards[shard][order_id] = day.isoformat()
            self._dirty.add(shard)

    @property
    def changed_shards(self) -> list[str]:
        return sorted(self._dirty)

    def save(self, s3, bucket: str, prefix: str) -> list[str]:
        """Write the changed shards; returns their keys."""
        keys = []
        for shard in self.changed_shards:
            key = shard_key(prefix, shard)
            body = json.dumps(self._shards[shard], sort_keys=True, separators=(",", ":")).encode()
            s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/json")
            keys.append(key)
        self._dirty.clear()
        return keys


def rebuild(
    s3, bucket: str, curated_prefix: str, index_prefix: str, remove_duplicates: bool = False, run_id: str = ""
) -> dict[str, int]:
    """Recreate the whole index from the curated partitions.

    For data written before the index existed, or after the index was lost. If an
    order is in more than one partition (left over from before moves were handled),
    the partition with its newest version wins; with ``remove_duplicates`` the other
    copies are taken out of their partitions too. Only shards whose contents change
    are written. Returns counts: orders, shards (written), duplicates,
    partitions_rewritten.
    """
    newest: dict[str, tuple] = {}
    by_day: dict[date, tuple[list, list[str]]] = {}
    duplicates = 0
    for day in storage.list_partitions(s3, bucket, curated_prefix):
        orders, keys = by_day[day] = storage.read_partition(s3, bucket, curated_prefix, day)
        for order in orders:
            current = newest.get(order.order_id)
            if current is not None:
                duplicates += 1
            if current is None or order.updated_at > current[0]:
                newest[order.order_id] = (order.updated_at, day)

    rewritten = 0
    if remove_duplicates and duplicates:
        run_id = run_id or "index-rebuild-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        for day, (orders, keys) in by_day.items():
            kept = [o for o in orders if newest[o.order_id][1] == day]
            if len(kept) == len(orders):
                continue
            if kept:
                storage.write_partition(s3, bucket, curated_prefix, day, kept, run_id, replace=keys)
            else:
                storage.delete_keys(s3, bucket, keys)
            rewritten += 1

    shards: dict[str, dict[str, str]] = {}
    for order_id, (_, day) in newest.items():
        shards.setdefault(shard_of(order_id), {})[order_id] = day.isoformat()
    old_keys = storage.list_keys(s3, bucket, storage.join_key(index_prefix) + "/", (".json",))
    index = OrderIndex(shards)
    index._dirty = {
        shard for shard, entries in shards.items()
        if shard_key(index_prefix, shard) not in old_keys or read_shard(s3, bucket, index_prefix, shard) != entries
    }
    written = index.save(s3, bucket, index_prefix)
    wanted = {shard_key(index_prefix, shard) for shard in shards}
    storage.delete_keys(s3, bucket, [k for k in old_keys if k not in wanted])
    return {"orders": len(newest), "shards": len(written), "duplicates": duplicates, "partitions_rewritten": rewritten}


def main(argv=None) -> int:
    """``python -m pipeline.order_index --curated-bucket B`` rebuilds the index."""
    import argparse

    from .job import DEFAULT_CURATED_PREFIX, DEFAULT_INDEX_PREFIX

    parser = argparse.ArgumentParser(prog="pipeline.order_index", description="Rebuild the order_id → dt index.")
    parser.add_argument("--curated-bucket", required=True)
    parser.add_argument("--curated-prefix", default=DEFAULT_CURATED_PREFIX)
    parser.add_argument("--index-prefix", default=DEFAULT_INDEX_PREFIX)
    parser.add_argument(
        "--remove-duplicates", action="store_true",
        help="also take older copies of an order out of other partitions",
    )
    parser.add_argument("--endpoint-url")
    parser.add_argument("--region")
    args = parser.parse_args(argv)
    import boto3

    s3 = boto3.client("s3", endpoint_url=args.endpoint_url, region_name=args.region)
    print(json.dumps(rebuild(s3, args.curated_bucket, args.curated_prefix, args.index_prefix, args.remove_duplicates)))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
