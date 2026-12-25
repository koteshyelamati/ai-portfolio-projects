import io
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from pipeline import storage
from pipeline.job import JobConfig, RejectThresholdExceeded, main, resolve_prefix, run_job

from .conftest import CURATED, RAW, put

HEADER = "order_id,customer_id,order_ts,status,currency,amount,updated_at,country\n"
DAY1 = (
    HEADER
    + "o-1,c-1,2026-12-24T10:00:00Z,placed,USD,10.00,2026-12-24T10:00:00Z,US\n"
    + "o-2,c-2,2026-12-24T23:30:00-02:00,placed,USD,5.00,2026-12-25T01:30:00Z,BR\n"  # 25th in UTC
    + "o-1,c-1,2026-12-24T10:00:00Z,paid,USD,10.00,2026-12-24T10:05:00Z,US\n"  # newer version
)


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 25, 3, 0, tzinfo=timezone.utc)

    def __call__(self):
        self.t += timedelta(seconds=1)
        return self.t


def config(**kw):
    return JobConfig(raw_bucket=RAW, raw_prefix="orders/ingest_date=2026-12-24/", curated_bucket=CURATED, **kw)


def statuses(s3, day):
    orders, _ = storage.read_partition(s3, CURATED, "curated/orders", day)
    return {o.order_id: o.status for o in orders}


def test_first_run_writes_partitions_rejects_and_manifest(s3):
    put(s3, "orders/ingest_date=2026-12-24/a.csv", DAY1)
    put(s3, "orders/ingest_date=2026-12-24/b.csv", HEADER + "o-3,c-3,yesterday,placed,USD,1.00,2026-12-24T10:00:00Z,US\n")
    put(s3, "orders/ingest_date=2026-12-24/_SUCCESS", "")

    m = run_job(s3, config(run_id="r1", max_reject_ratio=0.5), now=Clock())
    assert m.status == "succeeded"
    assert m.input_keys == ["orders/ingest_date=2026-12-24/a.csv", "orders/ingest_date=2026-12-24/b.csv"]
    assert (m.rows_valid, m.rows_rejected, m.duplicates_dropped) == (3, 1, 1)
    assert m.reject_ratio == 0.25
    assert m.partitions == {"2026-12-24": 1, "2026-12-25": 1}
    assert statuses(s3, date(2026, 12, 24)) == {"o-1": "paid"}
    assert statuses(s3, date(2026, 12, 25)) == {"o-2": "placed"}

    rejects = s3.get_object(Bucket=CURATED, Key=m.quarantine_key)["Body"].read().decode().splitlines()
    assert json.loads(rejects[0])["reasons"] == ["order_ts: not an ISO 8601 timestamp: 'yesterday'"]
    saved = json.loads(s3.get_object(Bucket=CURATED, Key="_manifests/orders/r1.json")["Body"].read())
    assert saved["status"] == "succeeded" and saved["finished_at"] > saved["started_at"]


def test_rerun_is_idempotent_and_leaves_unchanged_partitions_alone(s3):
    put(s3, "orders/ingest_date=2026-12-24/a.csv", DAY1)
    first = run_job(s3, config(run_id="r1"))
    m = run_job(s3, config(run_id="r2"))
    assert m.status == "succeeded" and m.partitions == {}
    assert m.partitions_unchanged == ["2026-12-24", "2026-12-25"]
    assert m.written_keys == [] and m.replaced_keys == []
    assert storage.list_keys(s3, CURATED, "curated/") == first.written_keys


def test_changed_partition_is_rewritten_and_unchanged_rows_keep_lineage(s3):
    put(s3, "orders/ingest_date=2026-12-24/a.csv", DAY1)
    run_job(s3, config(run_id="r1"))
    put(s3, "orders/ingest_date=2026-12-24/b.csv",
        HEADER + "o-9,c-9,2026-12-24T18:00:00Z,placed,USD,2.00,2026-12-24T18:00:00Z,US\n")
    m = run_job(s3, config(run_id="r2"))
    assert m.partitions == {"2026-12-24": 2} and m.partitions_unchanged == ["2026-12-25"]
    assert m.replaced_keys == ["curated/orders/dt=2026-12-24/part-r1.parquet"]
    orders, keys = storage.read_partition(s3, CURATED, "curated/orders", date(2026, 12, 24))
    assert keys == ["curated/orders/dt=2026-12-24/part-r2.parquet"]
    assert {o.order_id: o.run_id for o in orders} == {"o-1": "r1", "o-9": "r2"}


def test_later_batches_upsert_into_existing_partitions(s3):
    put(s3, "orders/ingest_date=2026-12-24/a.csv", DAY1)
    run_job(s3, config(run_id="r1"))
    later = (
        HEADER
        + "o-1,c-1,2026-12-24T10:00:00Z,shipped,USD,10.00,2026-12-25T08:00:00Z,US\n"
        + "o-4,c-4,2026-12-24T12:00:00Z,placed,GBP,7.00,2026-12-24T12:00:00Z,GB\n"
        + "o-2,c-2,2026-12-25T01:30:00Z,placed,USD,5.00,2026-12-25T01:30:00Z,BR\n"  # unchanged re-send
    )
    put(s3, "orders/ingest_date=2026-12-25/a.csv", later)
    m = run_job(s3, JobConfig(raw_bucket=RAW, raw_prefix="orders/ingest_date=2026-12-25/", curated_bucket=CURATED, run_id="r2"))
    assert m.partitions == {"2026-12-24": 2}
    assert m.partitions_unchanged == ["2026-12-25"]  # only the unchanged re-send landed there
    assert statuses(s3, date(2026, 12, 24)) == {"o-1": "shipped", "o-4": "placed"}
    orders, _ = storage.read_partition(s3, CURATED, "curated/orders", date(2026, 12, 25))
    assert orders[0].run_id == "r1"  # the unchanged re-send kept its original lineage

    stale = HEADER + "o-1,c-1,2026-12-24T10:00:00Z,paid,USD,10.00,2026-12-24T10:05:00Z,US\n"
    put(s3, "orders/ingest_date=2026-12-26/a.csv", stale)
    run_job(s3, JobConfig(raw_bucket=RAW, raw_prefix="orders/ingest_date=2026-12-26/", curated_bucket=CURATED, run_id="r3"))
    assert statuses(s3, date(2026, 12, 24))["o-1"] == "shipped"  # an older version never wins


def test_too_many_rejects_stops_before_curated_data_changes(s3):
    put(s3, "orders/ingest_date=2026-12-24/a.csv", DAY1)
    run_job(s3, config(run_id="r1"))
    before = storage.list_keys(s3, CURATED, "curated/")
    put(s3, "orders/ingest_date=2026-12-24/b.csv", "id,amount\n1,2\n")  # wrong file entirely
    with pytest.raises(RejectThresholdExceeded) as info:
        run_job(s3, config(run_id="r2", max_reject_ratio=0.2))
    m = info.value.manifest
    assert m.status == "failed_reject_threshold" and "curated data was not changed" in m.message
    assert storage.list_keys(s3, CURATED, "curated/") == before
    assert m.quarantine_key == "quarantine/orders/run_id=r2/rejects.jsonl"
    saved = json.loads(s3.get_object(Bucket=CURATED, Key="_manifests/orders/r2.json")["Body"].read())
    assert saved["status"] == "failed_reject_threshold"


def test_no_input_is_recorded_not_an_error(s3):
    m = run_job(s3, config(run_id="r0"))
    assert m.status == "no_input" and m.partitions == {}
    assert storage.list_keys(s3, CURATED, "") == ["_manifests/orders/r0.json"]


def test_generated_run_ids_are_time_ordered(s3):
    m = run_job(s3, config(), now=Clock())
    assert m.run_id.startswith("20261225T030001Z-")


@pytest.mark.parametrize(
    "kw, message",
    [
        ({"raw_prefix": "/"}, "raw_prefix"),
        ({"raw_bucket": " "}, "raw_bucket"),
        ({"max_reject_ratio": 1.5}, "max_reject_ratio"),
        ({"run_id": "../x"}, "run_id"),
        ({"quarantine_prefix": "curated/orders/"}, "distinct"),
    ],
)
def test_config_validation(kw, message):
    base = {"raw_bucket": RAW, "raw_prefix": "orders/", "curated_bucket": CURATED}
    with pytest.raises(ValueError, match=message):
        JobConfig(**{**base, **kw})


def test_cli_prints_the_manifest_and_uses_exit_codes(s3):
    put(s3, "in/a.csv", DAY1)
    out, err = io.StringIO(), io.StringIO()
    args = ["--raw-bucket", RAW, "--raw-prefix", "in/", "--curated-bucket", CURATED, "--run-id", "cli1"]
    assert main(args, s3=s3, out=out, err=err) == 0
    assert json.loads(out.getvalue())["partitions"] == {"2026-12-24": 1, "2026-12-25": 1}

    put(s3, "in/b.csv", "nope\n")
    out, err = io.StringIO(), io.StringIO()
    assert main(args[:-1] + ["cli2", "--max-reject-ratio", "0"], s3=s3, out=out, err=err) == 1
    assert json.loads(out.getvalue())["status"] == "failed_reject_threshold"
    assert err.getvalue().startswith("job failed:")

    err = io.StringIO()
    assert main(["--raw-bucket", RAW, "--raw-prefix", "", "--curated-bucket", CURATED], s3=s3, err=err) == 2
    assert "raw_prefix" in err.getvalue()


def test_resolve_prefix_fills_utc_dates():
    late_evening_in_la = datetime(2026, 12, 24, 23, 30, tzinfo=timezone(timedelta(hours=-8)))
    assert resolve_prefix("orders/ingest_date={yesterday}/", late_evening_in_la) == "orders/ingest_date=2026-12-24/"
    assert resolve_prefix("orders/{today}/", late_evening_in_la) == "orders/2026-12-25/"
    assert resolve_prefix("orders/fixed/", late_evening_in_la) == "orders/fixed/"
    with pytest.raises(ValueError, match="unknown placeholder"):
        resolve_prefix("orders/{tomorrow}/", late_evening_in_la)


def test_manifest_has_a_quality_summary(s3):
    put(s3, "orders/ingest_date=2026-12-24/a.csv", DAY1)
    put(s3, "orders/ingest_date=2026-12-24/b.csv", HEADER + "o-3,c-3,yesterday,placed,USD,1.00,2026-12-24T10:00:00Z,US\n")
    m = run_job(s3, config(run_id="r1", max_reject_ratio=0.5))
    assert m.quality == {
        "orders": 2,  # latest versions only: o-1 paid, o-2 placed
        "by_status": {"paid": 1, "placed": 1},
        "by_currency": {"USD": 2},
        "amount_by_currency": {"USD": "15.00"},
        "rejects_by_column": {"order_ts": 1},
    }
    saved = json.loads(s3.get_object(Bucket=CURATED, Key="_manifests/orders/r1.json")["Body"].read())
    assert saved["quality"] == m.quality


def test_failed_run_manifest_still_counts_rejects(s3):
    put(s3, "orders/ingest_date=2026-12-24/a.csv", HEADER + "o-3,c-3,yesterday,placed,USD,-1,2026-12-24T10:00:00Z,US\n")
    with pytest.raises(RejectThresholdExceeded) as caught:
        run_job(s3, config(run_id="r1"))
    assert caught.value.manifest.quality["rejects_by_column"] == {"amount": 1, "order_ts": 1}
    assert caught.value.manifest.quality["orders"] == 0
