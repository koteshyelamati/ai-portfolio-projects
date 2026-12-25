"""Orders whose order_ts is corrected to another day, and the order_id → dt index."""

import json
from datetime import date

import pytest

from pipeline import order_index, storage
from pipeline.job import JobConfig, run_job

from .conftest import CURATED, RAW, put

HEADER = "order_id,customer_id,order_ts,status,currency,amount,updated_at,country\n"
D24, D25, D26 = date(2026, 12, 24), date(2026, 12, 25), date(2026, 12, 26)


def row(order_id, ts, updated, status="placed", amount="10.00"):
    return f"{order_id},c-1,{ts},{status},USD,{amount},{updated},US\n"


def load(s3, prefix, name, *rows):
    put(s3, f"orders/ingest_date={prefix}/{name}", HEADER + "".join(rows))


def run(s3, prefix, run_id, **kw):
    return run_job(s3, JobConfig(raw_bucket=RAW, raw_prefix=f"orders/ingest_date={prefix}/",
                                 curated_bucket=CURATED, run_id=run_id, **kw))


def ids(s3, day):
    orders, _ = storage.read_partition(s3, CURATED, "curated/orders", day)
    return sorted(o.order_id for o in orders)


def index_entry(s3, order_id):
    shard = order_index.read_shard(s3, CURATED, "_index/orders", order_index.shard_of(order_id))
    return shard.get(order_id)


def test_first_run_indexes_every_order(s3):
    load(s3, "a", "1.csv", row("o-1", "2026-12-24T10:00:00Z", "2026-12-24T10:00:00Z"),
         row("o-2", "2026-12-25T10:00:00Z", "2026-12-25T10:00:00Z"))
    m = run(s3, "a", "r1")
    assert index_entry(s3, "o-1") == "2026-12-24" and index_entry(s3, "o-2") == "2026-12-25"
    assert m.index_keys and all(k.startswith("_index/orders/shard=") for k in m.index_keys)
    assert m.orders_moved == 0


def test_newer_version_on_another_day_moves_the_order(s3):
    load(s3, "a", "1.csv", row("o-1", "2026-12-24T10:00:00Z", "2026-12-24T10:00:00Z"),
         row("o-2", "2026-12-24T11:00:00Z", "2026-12-24T11:00:00Z"))
    run(s3, "a", "r1")
    load(s3, "b", "1.csv", row("o-1", "2026-12-25T09:00:00Z", "2026-12-25T12:00:00Z", "paid"))
    m = run(s3, "b", "r2")
    assert ids(s3, D24) == ["o-2"] and ids(s3, D25) == ["o-1"]
    assert m.orders_moved == 1 and m.partitions == {"2026-12-24": 1, "2026-12-25": 1}
    assert index_entry(s3, "o-1") == "2026-12-25"


def test_moving_the_last_order_out_deletes_the_partition(s3):
    load(s3, "a", "1.csv", row("o-1", "2026-12-24T10:00:00Z", "2026-12-24T10:00:00Z"))
    first = run(s3, "a", "r1")
    load(s3, "b", "1.csv", row("o-1", "2026-12-25T09:00:00Z", "2026-12-25T12:00:00Z"))
    m = run(s3, "b", "r2")
    assert storage.list_partitions(s3, CURATED, "curated/orders") == [D25]
    assert m.partitions["2026-12-24"] == 0 and first.written_keys[0] in m.replaced_keys


def test_stale_version_for_another_day_is_ignored(s3):
    load(s3, "a", "1.csv", row("o-1", "2026-12-24T10:00:00Z", "2026-12-24T15:00:00Z", "shipped"))
    run(s3, "a", "r1")
    # A late file carries an older version that still had the wrong day.
    load(s3, "b", "1.csv", row("o-1", "2026-12-23T10:00:00Z", "2026-12-24T09:00:00Z"))
    m = run(s3, "b", "r2")
    assert m.stale_versions_ignored == 1 and m.orders_moved == 0
    assert m.partitions == {} and m.written_keys == []
    assert storage.list_partitions(s3, CURATED, "curated/orders") == [D24]
    assert index_entry(s3, "o-1") == "2026-12-24"


def test_order_can_move_back_and_rerun_is_idempotent(s3):
    load(s3, "a", "1.csv", row("o-1", "2026-12-24T10:00:00Z", "2026-12-24T10:00:00Z"),
         row("o-2", "2026-12-24T11:00:00Z", "2026-12-24T11:00:00Z"))
    run(s3, "a", "r1")
    load(s3, "b", "1.csv", row("o-1", "2026-12-26T10:00:00Z", "2026-12-26T11:00:00Z"))
    run(s3, "b", "r2")
    load(s3, "c", "1.csv", row("o-1", "2026-12-24T10:00:00Z", "2026-12-26T12:00:00Z", "paid"))
    m = run(s3, "c", "r3")
    assert m.orders_moved == 1
    assert ids(s3, D24) == ["o-1", "o-2"] and storage.list_partitions(s3, CURATED, "curated/orders") == [D24]
    again = run(s3, "c", "r4")
    assert again.partitions == {} and again.index_keys == [] and again.orders_moved == 0


def test_run_stopped_before_the_index_was_saved_is_fixed_by_a_rerun(s3, monkeypatch):
    load(s3, "a", "1.csv", row("o-1", "2026-12-24T10:00:00Z", "2026-12-24T10:00:00Z"),
         row("o-2", "2026-12-24T11:00:00Z", "2026-12-24T11:00:00Z"))
    run(s3, "a", "r1")
    load(s3, "b", "1.csv", row("o-1", "2026-12-25T09:00:00Z", "2026-12-25T12:00:00Z"))

    def crash(*a, **k):
        raise RuntimeError("stopped")

    monkeypatch.setattr(order_index.OrderIndex, "save", crash)
    with pytest.raises(RuntimeError):
        run(s3, "b", "r2")
    monkeypatch.undo()
    assert index_entry(s3, "o-1") == "2026-12-24"  # partitions written, index not
    m = run(s3, "b", "r3")
    assert ids(s3, D24) == ["o-2"] and ids(s3, D25) == ["o-1"]
    assert m.orders_moved == 0 and m.partitions_unchanged == ["2026-12-25"]
    assert index_entry(s3, "o-1") == "2026-12-25"


def test_rebuild_recreates_the_index_and_prefers_the_newest_copy(s3):
    load(s3, "a", "1.csv", row("o-1", "2026-12-24T10:00:00Z", "2026-12-24T10:00:00Z"),
         row("o-2", "2026-12-25T10:00:00Z", "2026-12-25T10:00:00Z"))
    run(s3, "a", "r1")
    # Data from before the index: a duplicate copy of o-1 in another day, newer.
    orders, _ = storage.read_partition(s3, CURATED, "curated/orders", D24)
    from dataclasses import replace
    from datetime import datetime, timezone

    newer = replace(orders[0], order_ts=datetime(2026, 12, 26, 1, tzinfo=timezone.utc),
                    updated_at=datetime(2026, 12, 26, 2, tzinfo=timezone.utc))
    storage.write_partition(s3, CURATED, "curated/orders", D26, [newer], "old")
    put(s3, "_index/orders/shard=zz.json", "{}", bucket=CURATED)  # left over

    result = order_index.rebuild(s3, CURATED, "curated/orders", "_index/orders")
    assert result == {"orders": 2, "shards": 1, "duplicates": 1, "partitions_rewritten": 0}  # only o-1 changed
    assert index_entry(s3, "o-1") == "2026-12-26" and index_entry(s3, "o-2") == "2026-12-25"
    assert "_index/orders/shard=zz.json" not in storage.list_keys(s3, CURATED, "_index/")

    assert ids(s3, D24) == ["o-1"]  # reported, left alone without remove_duplicates

    result = order_index.rebuild(s3, CURATED, "curated/orders", "_index/orders", remove_duplicates=True)
    assert result == {"orders": 2, "shards": 0, "duplicates": 1, "partitions_rewritten": 1}
    assert storage.list_partitions(s3, CURATED, "curated/orders") == [D25, D26]
    assert order_index.rebuild(s3, CURATED, "curated/orders", "_index/orders")["duplicates"] == 0


def test_index_shards_and_bad_shard_contents(s3):
    assert order_index.shard_of("o-1") == order_index.shard_of("o-1")
    assert len({order_index.shard_of(f"o-{i}") for i in range(2000)}) == 256
    put(s3, "_index/orders/shard=00.json", json.dumps(["not", "a", "dict"]), bucket=CURATED)
    with pytest.raises(ValueError, match="not an object"):
        order_index.read_shard(s3, CURATED, "_index/orders", "00")
    index = order_index.OrderIndex({})
    with pytest.raises(KeyError):
        index.set("o-1", D24)


def test_index_prefix_may_not_overlap_the_others():
    with pytest.raises(ValueError, match="not nested"):
        JobConfig(raw_bucket=RAW, raw_prefix="orders/", curated_bucket=CURATED, index_prefix="curated/orders/_index")
    with pytest.raises(ValueError, match="distinct"):
        JobConfig(raw_bucket=RAW, raw_prefix="orders/", curated_bucket=CURATED, index_prefix="_manifests/orders")


def test_rebuild_cli(s3, capsys, monkeypatch):
    load(s3, "a", "1.csv", row("o-1", "2026-12-24T10:00:00Z", "2026-12-24T10:00:00Z"))
    run(s3, "a", "r1")
    import boto3

    monkeypatch.setattr(boto3, "client", lambda *a, **k: s3)
    assert order_index.main(["--curated-bucket", CURATED]) == 0
    assert json.loads(capsys.readouterr().out) == {"orders": 1, "shards": 0, "duplicates": 0, "partitions_rewritten": 0}  # already up to date


def test_stale_versions_are_left_out_of_the_quality_summary(s3):
    load(s3, "a", "1.csv", row("o-1", "2026-12-24T10:00:00Z", "2026-12-24T15:00:00Z", "shipped"))
    run(s3, "a", "r1")
    load(s3, "b", "1.csv", row("o-1", "2026-12-23T10:00:00Z", "2026-12-24T09:00:00Z"),
         row("o-2", "2026-12-24T10:00:00Z", "2026-12-24T10:00:00Z", amount="2.50"))
    m = run(s3, "b", "r2")
    assert m.quality["orders"] == 1 and m.quality["amount_by_currency"] == {"USD": "2.50"}
