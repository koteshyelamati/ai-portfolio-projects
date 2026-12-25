import gzip
import io
import json
from datetime import date
from decimal import Decimal

import pyarrow.parquet as pq
import pytest

from pipeline import storage
from pipeline.transform import parse_csv

from .conftest import CURATED, RAW, put

CSV = (
    "order_id,customer_id,order_ts,status,currency,amount,updated_at,country\n"
    "o-1,c-1,2026-12-24T10:00:00Z,placed,USD,10.50,2026-12-24T10:00:00Z,US\n"
    "o-2,c-2,2026-12-24T11:00:00+01:00,paid,EUR,99.99,2026-12-24T11:00:00+01:00,\n"
)


def test_list_keys_paginates_sorts_and_filters(s3):
    for i in range(7):
        put(s3, f"in/{6 - i:02d}.csv", "x")
    put(s3, "in/readme.txt", "x")
    put(s3, "in/z.csv.gz", "x")
    put(s3, "other/a.csv", "x")

    real = s3.list_objects_v2
    pages = []

    def small_pages(**kwargs):  # force pagination
        pages.append(kwargs.get("ContinuationToken"))
        return real(MaxKeys=3, **kwargs)

    s3.list_objects_v2 = small_pages
    keys = storage.list_keys(s3, RAW, "in/", storage.RAW_SUFFIXES)
    assert keys == [f"in/{i:02d}.csv" for i in range(7)] + ["in/z.csv.gz"]
    assert len(pages) == 3 and pages[0] is None


def test_read_object_gunzips_and_enforces_the_size_limit(s3):
    put(s3, "in/a.csv.gz", gzip.compress(CSV.encode()))
    assert storage.read_object(s3, RAW, "in/a.csv.gz") == CSV.encode()
    with pytest.raises(storage.ObjectTooLarge):
        storage.read_object(s3, RAW, "in/a.csv.gz", max_bytes=10)
    with pytest.raises(storage.ObjectTooLarge, match="uncompressed"):
        storage.read_object(s3, RAW, "in/a.csv.gz", max_bytes=len(CSV) - 1)


def test_parquet_round_trip_keeps_types_and_lineage(s3):
    orders, _ = parse_csv(CSV.encode(), "in/a.csv")
    key = storage.write_partition(s3, CURATED, "curated/orders", date(2026, 12, 24), orders, "run1")
    assert key == "curated/orders/dt=2026-12-24/part-run1.parquet"

    table = pq.read_table(io.BytesIO(s3.get_object(Bucket=CURATED, Key=key)["Body"].read()))
    assert table.schema == storage.ORDER_SCHEMA
    assert table.column("amount").to_pylist() == [Decimal("10.50"), Decimal("99.99")]

    back, keys = storage.read_partition(s3, CURATED, "curated/orders", date(2026, 12, 24))
    assert keys == [key]
    assert [o.order_ts for o in back] == [o.order_ts for o in orders]
    assert back[1].country is None and back[0].run_id == "run1"
    assert back[0].source_key == "in/a.csv" and back[0].source_line == 2


def test_write_partition_replaces_old_files_after_writing_the_new_one(s3):
    orders, _ = parse_csv(CSV.encode(), "in/a.csv")
    day = date(2026, 12, 24)
    old = [storage.write_partition(s3, CURATED, "c", day, orders, f"old{i}") for i in range(2)]
    deleted = []
    real = s3.delete_objects

    def spy(**kwargs):
        listed = storage.list_keys(s3, CURATED, "c/dt=2026-12-24/")
        assert "c/dt=2026-12-24/part-new.parquet" in listed  # new file is already there
        deleted.extend(o["Key"] for o in kwargs["Delete"]["Objects"])
        return real(**kwargs)

    s3.delete_objects = spy
    storage.write_partition(s3, CURATED, "c", day, orders, "new", replace=old)
    assert sorted(deleted) == sorted(old)
    assert storage.list_keys(s3, CURATED, "c/") == ["c/dt=2026-12-24/part-new.parquet"]


def test_write_partition_reports_failed_deletes(s3):
    orders, _ = parse_csv(CSV.encode(), "in/a.csv")
    s3.delete_objects = lambda **kw: {"Errors": [{"Key": "c/dt=2026-12-24/part-old.parquet", "Code": "AccessDenied"}]}
    with pytest.raises(RuntimeError, match="part-old.parquet"):
        storage.write_partition(s3, CURATED, "c", date(2026, 12, 24), orders, "new", replace=["c/dt=2026-12-24/part-old.parquet"])


def test_table_to_orders_rejects_unexpected_files():
    import pyarrow as pa

    with pytest.raises(ValueError, match="missing columns"):
        storage.table_to_orders(pa.table({"order_id": ["x"]}))


def test_write_rejects_as_json_lines(s3):
    _, rejects = parse_csv(b"order_id,amount\n", "in/bad.csv")
    assert storage.write_rejects(s3, CURATED, "q", "r1", []) is None
    key = storage.write_rejects(s3, CURATED, "q", "r1", rejects)
    assert key == "q/run_id=r1/rejects.jsonl"
    lines = s3.get_object(Bucket=CURATED, Key=key)["Body"].read().decode().splitlines()
    assert json.loads(lines[0])["source_key"] == "in/bad.csv"


def test_join_key():
    assert storage.join_key("/a/", "", "b/", "c") == "a/b/c"


def test_list_partitions_finds_days_with_parquet_files(s3):
    for key in ("curated/orders/dt=2026-12-25/part-a.parquet", "curated/orders/dt=2026-12-24/part-b.parquet",
                "curated/orders/dt=2026-12-24/part-c.parquet", "curated/orders/dt=2026-12-26/_SUCCESS",
                "curated/orders/dt=not-a-day/part.parquet", "curated/orders/other/part.parquet"):
        put(s3, key, b"x", bucket=CURATED)
    assert storage.list_partitions(s3, CURATED, "curated/orders") == [date(2026, 12, 24), date(2026, 12, 25)]
    assert storage.list_partitions(s3, CURATED, "curated/none") == []


def test_delete_keys_batches_by_1000(s3):
    keys = [f"curated/orders/dt=2026-12-24/part-{i:04}.parquet" for i in range(1005)]
    calls = []
    real = s3.delete_objects

    def spy(**kw):
        calls.append(len(kw["Delete"]["Objects"]))
        return real(**kw)

    s3.delete_objects = spy
    storage.delete_keys(s3, CURATED, keys)
    storage.delete_keys(s3, CURATED, [])
    assert calls == [1000, 5]
