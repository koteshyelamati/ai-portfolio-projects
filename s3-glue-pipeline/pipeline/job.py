"""The batch job: raw CSVs under a prefix → curated Parquet partitions.

    python -m pipeline.job --raw-bucket RAW --raw-prefix orders/ingest_date=2026-12-24/ \
        --curated-bucket CURATED [--max-reject-ratio 0.1] [--endpoint-url http://localhost:5000]

1. Read every ``.csv`` / ``.csv.gz`` object under the raw prefix (key order).
2. Validate rows; rejects go to ``quarantine/…/run_id=<id>/rejects.jsonl`` with reasons.
3. Stop before touching curated data when the reject ratio is over the limit.
4. Keep the latest version of each order, merge it into the existing
   ``dt=YYYY-MM-DD`` partitions (upsert) and rewrite only those partitions.
5. Write a run manifest to ``_manifests/…/<run_id>.json``.

Rerunning the same input is idempotent: the merge keeps one row per order.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Optional, Sequence, TextIO

from . import storage
from .order_index import OrderIndex
from .transform import Order, Reject, by_partition, latest_by_order, parse_csv, quality_summary, upsert

DEFAULT_CURATED_PREFIX = "curated/orders"
DEFAULT_QUARANTINE_PREFIX = "quarantine/orders"
DEFAULT_MANIFEST_PREFIX = "_manifests/orders"
DEFAULT_INDEX_PREFIX = "_index/orders"
DEFAULT_MAX_REJECT_RATIO = 0.1


@dataclass(frozen=True)
class JobConfig:
    raw_bucket: str
    raw_prefix: str
    curated_bucket: str
    curated_prefix: str = DEFAULT_CURATED_PREFIX
    quarantine_prefix: str = DEFAULT_QUARANTINE_PREFIX
    manifest_prefix: str = DEFAULT_MANIFEST_PREFIX
    index_prefix: str = DEFAULT_INDEX_PREFIX
    max_reject_ratio: float = DEFAULT_MAX_REJECT_RATIO
    run_id: str = ""

    def __post_init__(self) -> None:
        for name in ("raw_bucket", "curated_bucket"):
            if not getattr(self, name).strip():
                raise ValueError(f"{name} is required")
        if not self.raw_prefix.strip("/"):
            raise ValueError("raw_prefix must not be empty (it would read the whole bucket)")
        if not 0.0 <= self.max_reject_ratio <= 1.0:
            raise ValueError("max_reject_ratio must be between 0 and 1")
        if self.run_id and not all(c.isalnum() or c in "-_" for c in self.run_id):
            raise ValueError("run_id may only contain letters, digits, '-' and '_'")
        names = (self.curated_prefix, self.quarantine_prefix, self.manifest_prefix, self.index_prefix)
        prefixes = [p.strip("/") for p in names]
        if "" in prefixes or any(
            a == b or a.startswith(b + "/") for i, a in enumerate(prefixes) for j, b in enumerate(prefixes) if i != j
        ):
            raise ValueError("curated, quarantine, manifest and index prefixes must be distinct, non-empty and not nested")


@dataclass
class Manifest:
    run_id: str
    status: str  # succeeded | no_input | failed_reject_threshold
    started_at: str
    finished_at: str = ""
    raw: str = ""
    input_keys: list[str] = field(default_factory=list)
    rows_valid: int = 0
    rows_rejected: int = 0
    reject_ratio: float = 0.0
    duplicates_dropped: int = 0  # repeated versions of an order within this input
    partitions: dict[str, int] = field(default_factory=dict)  # dt → rows in the rewritten partition
    partitions_unchanged: list[str] = field(default_factory=list)  # touched only by unchanged re-sends
    orders_moved: int = 0  # newer versions whose order_ts moved them to another day
    stale_versions_ignored: int = 0  # older than the stored copy in another day's partition
    index_keys: list[str] = field(default_factory=list)  # order index shards rewritten
    written_keys: list[str] = field(default_factory=list)
    replaced_keys: list[str] = field(default_factory=list)
    quarantine_key: Optional[str] = None
    quality: dict = field(default_factory=dict)  # see transform.quality_summary
    message: str = ""


class RejectThresholdExceeded(RuntimeError):
    def __init__(self, manifest: Manifest):
        super().__init__(manifest.message)
        self.manifest = manifest


_DATE_TOKENS = {"{today}": 0, "{yesterday}": 1}


def resolve_prefix(template: str, now: datetime) -> str:
    """Fill ``{today}`` / ``{yesterday}`` (UTC dates) so a scheduled trigger can pass a
    fixed argument such as ``orders/ingest_date={yesterday}/``."""
    result = template
    for token, days_back in _DATE_TOKENS.items():
        result = result.replace(token, (now.astimezone(timezone.utc).date() - timedelta(days=days_back)).isoformat())
    if "{" in result or "}" in result:
        raise ValueError(f"unknown placeholder in prefix {template!r}; use {{today}} or {{yesterday}}")
    return result


def new_run_id(now: datetime) -> str:
    return now.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]


def run_job(s3, config: JobConfig, now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> Manifest:
    started = now()
    run_id = config.run_id or new_run_id(started)
    manifest = Manifest(
        run_id=run_id, status="succeeded", started_at=started.isoformat(),
        raw=f"s3://{config.raw_bucket}/{config.raw_prefix}",
    )
    manifest_key = storage.join_key(config.manifest_prefix, f"{run_id}.json")

    def finish(status: str, message: str = "") -> Manifest:
        manifest.status, manifest.message = status, message
        manifest.finished_at = now().isoformat()
        storage.write_json(s3, config.curated_bucket, manifest_key, asdict(manifest))
        return manifest

    keys = storage.list_keys(s3, config.raw_bucket, config.raw_prefix, storage.RAW_SUFFIXES)
    manifest.input_keys = keys
    if not keys:
        return finish("no_input", "no .csv or .csv.gz objects under the raw prefix")

    orders: list[Order] = []
    rejects: list[Reject] = []
    for key in keys:
        good, bad = parse_csv(storage.read_object(s3, config.raw_bucket, key), key)
        orders.extend(good)
        rejects.extend(bad)
    total = len(orders) + len(rejects)
    manifest.rows_valid, manifest.rows_rejected = len(orders), len(rejects)
    manifest.reject_ratio = round(len(rejects) / total, 4) if total else 0.0
    manifest.quarantine_key = storage.write_rejects(
        s3, config.curated_bucket, config.quarantine_prefix, run_id, rejects
    )
    if manifest.reject_ratio > config.max_reject_ratio:
        manifest.quality = quality_summary([], rejects)
        finish(
            "failed_reject_threshold",
            f"{len(rejects)} of {total} rows rejected ({manifest.reject_ratio:.1%}), over the "
            f"{config.max_reject_ratio:.1%} limit; curated data was not changed",
        )
        raise RejectThresholdExceeded(manifest)

    latest = latest_by_order(orders)
    manifest.duplicates_dropped = len(orders) - len(latest)
    index = OrderIndex.load(s3, config.curated_bucket, config.index_prefix, (o.order_id for o in latest))
    partitions = _Partitions(s3, config)
    incoming = by_partition(latest)

    # A newer version on another day moves the order: take the stored copy out of its
    # old partition. An older version than what's stored elsewhere is dropped. The index
    # only says where to look; the stored row decides.
    removals: dict[date, set[str]] = {}
    for order in latest:
        old_day = index.get(order.order_id)
        if old_day is None or old_day == order.order_date:
            continue
        stored = next((o for o in partitions.get(old_day) if o.order_id == order.order_id), None)
        if stored is None:
            continue  # index is stale (e.g. a run stopped before saving it)
        if upsert([stored], [order])[0] is stored:
            incoming[order.order_date].remove(order)
            manifest.stale_versions_ignored += 1
        else:
            removals.setdefault(old_day, set()).add(order.order_id)
            manifest.orders_moved += 1

    manifest.quality = quality_summary((o for day in incoming.values() for o in day), rejects)
    for day in sorted(set(incoming) | set(removals)):
        existing = partitions.get(day)
        existing_keys = partitions.keys[day]
        gone = removals.get(day, set())
        merged = upsert([o for o in existing if o.order_id not in gone], incoming.get(day, []))
        for order in incoming.get(day, []):
            index.set(order.order_id, day)
        if len(existing_keys) == 1 and merged == sorted(existing, key=lambda o: (o.order_ts, o.order_id)):
            # Only unchanged re-sends: leave the file (and its readers) alone.
            manifest.partitions_unchanged.append(day.isoformat())
            continue
        if not merged and not existing_keys:
            continue  # every incoming row for this day was a stale version
        manifest.partitions[day.isoformat()] = len(merged)
        if not merged:  # its last order moved away
            storage.delete_keys(s3, config.curated_bucket, existing_keys)
            manifest.replaced_keys.extend(existing_keys)
            continue
        written = storage.write_partition(
            s3, config.curated_bucket, config.curated_prefix, day, merged, run_id, replace=existing_keys
        )
        manifest.written_keys.append(written)
        manifest.replaced_keys.extend(k for k in existing_keys if k != written)
    # Partitions first, index last: if the run stops in between, the index points at
    # the old day, the stored-row check above finds nothing there, and a rerun fixes it.
    manifest.index_keys = index.save(s3, config.curated_bucket, config.index_prefix)
    return finish("succeeded")


class _Partitions:
    """Curated partitions read at most once per run."""

    def __init__(self, s3, config: JobConfig):
        self._s3, self._config = s3, config
        self._orders: dict[date, list[Order]] = {}
        self.keys: dict[date, list[str]] = {}

    def get(self, day: date) -> list[Order]:
        if day not in self._orders:
            self._orders[day], self.keys[day] = storage.read_partition(
                self._s3, self._config.curated_bucket, self._config.curated_prefix, day
            )
        return self._orders[day]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pipeline.job", description="Raw order CSVs in S3 → curated Parquet.")
    parser.add_argument("--raw-bucket", required=True)
    parser.add_argument(
        "--raw-prefix", required=True,
        help="e.g. orders/ingest_date=2026-12-24/; {today} and {yesterday} are filled with UTC dates",
    )
    parser.add_argument("--curated-bucket", required=True)
    parser.add_argument("--curated-prefix", default=DEFAULT_CURATED_PREFIX)
    parser.add_argument("--quarantine-prefix", default=DEFAULT_QUARANTINE_PREFIX)
    parser.add_argument("--manifest-prefix", default=DEFAULT_MANIFEST_PREFIX)
    parser.add_argument("--index-prefix", default=DEFAULT_INDEX_PREFIX)
    parser.add_argument("--max-reject-ratio", type=float, default=DEFAULT_MAX_REJECT_RATIO)
    parser.add_argument("--run-id", default="")
    parser.add_argument("--endpoint-url", help="S3 endpoint for local testing (moto server, LocalStack)")
    parser.add_argument("--region", default=None)
    return parser


def config_from_args(args: argparse.Namespace, now: Optional[datetime] = None) -> JobConfig:
    raw_prefix = resolve_prefix(args.raw_prefix, now or datetime.now(timezone.utc))
    return JobConfig(
        raw_bucket=args.raw_bucket, raw_prefix=raw_prefix, curated_bucket=args.curated_bucket,
        curated_prefix=args.curated_prefix, quarantine_prefix=args.quarantine_prefix,
        manifest_prefix=args.manifest_prefix, index_prefix=args.index_prefix, max_reject_ratio=args.max_reject_ratio, run_id=args.run_id,
    )


def main(argv: Sequence[str] | None = None, s3=None, out: TextIO | None = None, err: TextIO | None = None) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    args = build_parser().parse_args(argv)
    try:
        config = config_from_args(args)
    except ValueError as exc:
        print(f"configuration error: {exc}", file=err)
        return 2
    if s3 is None:  # pragma: no cover - real AWS
        import boto3

        s3 = boto3.client("s3", endpoint_url=args.endpoint_url, region_name=args.region)
    try:
        manifest = run_job(s3, config)
    except RejectThresholdExceeded as exc:
        print(json.dumps(asdict(exc.manifest), indent=2), file=out)
        print(f"job failed: {exc}", file=err)
        return 1
    print(json.dumps(asdict(manifest), indent=2), file=out)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
