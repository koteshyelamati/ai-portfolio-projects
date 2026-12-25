"""S3 reads and writes: raw CSV objects in, Parquet partitions and JSON out.

Every function takes a boto3 S3 client, so tests run against moto and the Glue
job passes the client it was given.
"""

from __future__ import annotations

import gzip
import io
import json
from datetime import date, datetime, timezone
from typing import Iterable, Sequence

import pyarrow as pa
import pyarrow.parquet as pq

from .transform import Order, Reject

RAW_SUFFIXES = (".csv", ".csv.gz")
MAX_OBJECT_BYTES = 512 * 1024 * 1024  # a Glue Python shell job holds a file in memory

ORDER_SCHEMA = pa.schema(
    [
        pa.field("order_id", pa.string(), nullable=False),
        pa.field("customer_id", pa.string(), nullable=False),
        pa.field("order_ts", pa.timestamp("us", tz="UTC"), nullable=False),
        pa.field("status", pa.string(), nullable=False),
        pa.field("currency", pa.string(), nullable=False),
        pa.field("amount", pa.decimal128(12, 2), nullable=False),
        pa.field("updated_at", pa.timestamp("us", tz="UTC"), nullable=False),
        pa.field("country", pa.string()),
        pa.field("source_key", pa.string(), nullable=False),
        pa.field("source_line", pa.int32(), nullable=False),
        pa.field("run_id", pa.string(), nullable=False),
    ]
)
# order_date is not a column: it is the dt= partition in the key, as Glue/Athena expect.
COLUMNS = ORDER_SCHEMA.names


class ObjectTooLarge(RuntimeError):
    pass


def join_key(*parts: str) -> str:
    return "/".join(p.strip("/") for p in parts if p and p.strip("/"))


def list_keys(s3, bucket: str, prefix: str, suffixes: Sequence[str] | None = None) -> list[str]:
    """Every key under ``prefix`` (paginated), sorted, optionally filtered by suffix."""
    keys: list[str] = []
    token = None
    while True:
        kwargs = {"Bucket": bucket, "Prefix": prefix}
        if token:
            kwargs["ContinuationToken"] = token
        page = s3.list_objects_v2(**kwargs)
        for item in page.get("Contents", []):
            key = item["Key"]
            if suffixes is None or key.endswith(tuple(suffixes)):
                keys.append(key)
        if not page.get("IsTruncated"):
            break
        token = page["NextContinuationToken"]
    return sorted(keys)


def read_object(s3, bucket: str, key: str, max_bytes: int = MAX_OBJECT_BYTES) -> bytes:
    """An object's bytes, gunzipped when the key ends in ``.gz``."""
    head = s3.head_object(Bucket=bucket, Key=key)
    if head["ContentLength"] > max_bytes:
        raise ObjectTooLarge(f"s3://{bucket}/{key} is {head['ContentLength']} bytes (limit {max_bytes})")
    body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    if key.endswith(".gz"):
        body = gzip.decompress(body)
        if len(body) > max_bytes:
            raise ObjectTooLarge(f"s3://{bucket}/{key} is over {max_bytes} bytes uncompressed")
    return body


def partition_prefix(prefix: str, day: date) -> str:
    return join_key(prefix, f"dt={day.isoformat()}") + "/"


def orders_to_table(orders: Iterable[Order], run_id: str) -> pa.Table:
    rows = list(orders)
    data = {
        "order_id": [o.order_id for o in rows],
        "customer_id": [o.customer_id for o in rows],
        "order_ts": [o.order_ts for o in rows],
        "status": [o.status for o in rows],
        "currency": [o.currency for o in rows],
        "amount": [o.amount for o in rows],
        "updated_at": [o.updated_at for o in rows],
        "country": [o.country for o in rows],
        "source_key": [o.source_key for o in rows],
        "source_line": [o.source_line for o in rows],
        "run_id": [o.run_id or run_id for o in rows],
    }
    return pa.Table.from_pydict(data, schema=ORDER_SCHEMA)


def table_to_orders(table: pa.Table) -> list[Order]:
    missing = [c for c in COLUMNS if c not in table.column_names]
    if missing:
        raise ValueError(f"curated file is missing columns: {', '.join(missing)}")
    orders = []
    for r in table.select(COLUMNS).to_pylist():
        r["order_ts"] = _utc(r["order_ts"])
        r["updated_at"] = _utc(r["updated_at"])
        orders.append(Order(**r))
    return orders


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def read_partition(s3, bucket: str, prefix: str, day: date) -> tuple[list[Order], list[str]]:
    """The orders already in one curated partition, and the keys they came from."""
    keys = list_keys(s3, bucket, partition_prefix(prefix, day), (".parquet",))
    orders: list[Order] = []
    for key in keys:
        body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
        orders.extend(table_to_orders(pq.read_table(io.BytesIO(body))))
    return orders, keys


def write_partition(
    s3, bucket: str, prefix: str, day: date, orders: Sequence[Order], run_id: str, replace: Sequence[str] = ()
) -> str:
    """Write one partition as a single Parquet file, then delete the files it replaces.

    The new file goes in first, so the partition is never empty; a reader that
    lists it in between can briefly see both versions (S3 has no rename).
    """
    buffer = io.BytesIO()
    pq.write_table(orders_to_table(orders, run_id), buffer, compression="snappy")
    key = partition_prefix(prefix, day) + f"part-{run_id}.parquet"
    s3.put_object(Bucket=bucket, Key=key, Body=buffer.getvalue(), ContentType="application/vnd.apache.parquet")
    delete_keys(s3, bucket, [k for k in replace if k != key])
    return key


def delete_keys(s3, bucket: str, keys: Sequence[str]) -> None:
    """Delete objects in batches of 1000 (the DeleteObjects limit); any failure raises."""
    for start in range(0, len(keys), 1000):
        batch = [{"Key": k} for k in keys[start:start + 1000]]
        response = s3.delete_objects(Bucket=bucket, Delete={"Objects": batch, "Quiet": True})
        if response.get("Errors"):
            failed = ", ".join(e["Key"] for e in response["Errors"])
            raise RuntimeError(f"could not delete replaced files: {failed}")


def list_partitions(s3, bucket: str, prefix: str) -> list[date]:
    """The ``dt=`` days that have at least one Parquet file under ``prefix``."""
    days = set()
    root = join_key(prefix) + "/"
    for key in list_keys(s3, bucket, root, (".parquet",)):
        part = key[len(root):].split("/", 1)[0]
        if part.startswith("dt="):
            try:
                days.add(date.fromisoformat(part[3:]))
            except ValueError:
                continue  # not one of ours
    return sorted(days)


def write_rejects(s3, bucket: str, prefix: str, run_id: str, rejects: Sequence[Reject]) -> str | None:
    """Rejected rows as JSON Lines, one object per run; None when there were none."""
    if not rejects:
        return None
    body = "".join(json.dumps(r.to_json(), ensure_ascii=False) + "\n" for r in rejects)
    key = join_key(prefix, f"run_id={run_id}", "rejects.jsonl")
    s3.put_object(Bucket=bucket, Key=key, Body=body.encode(), ContentType="application/x-ndjson")
    return key


def write_json(s3, bucket: str, key: str, payload: dict) -> None:
    body = json.dumps(payload, indent=2, sort_keys=True, default=str).encode()
    s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/json")
