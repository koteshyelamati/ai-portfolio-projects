"""The Spark job against the Python shell job, on local PySpark.

Each scenario feeds the same raw files to both jobs (the shell job on moto, the
Spark job on a local directory) and compares the curated rows and the manifests.
"""

import json
import shutil
from datetime import date
from pathlib import Path

import pyarrow.parquet as pq
import pytest

pyspark = pytest.importorskip("pyspark")

from pipeline import storage  # noqa: E402
from pipeline.job import JobConfig, RejectThresholdExceeded, run_job  # noqa: E402
from pipeline.spark_job import (  # noqa: E402
    RejectThresholdExceeded as SparkRejectThresholdExceeded,
    SparkJobConfig,
    configure,
    run_spark_job,
)

from .conftest import CURATED, RAW, put  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HEADER = "order_id,customer_id,order_ts,status,currency,amount,updated_at,country\n"
COMPARED = ("status", "input_keys", "rows_valid", "rows_rejected", "reject_ratio", "duplicates_dropped",
            "orders_moved", "stale_versions_ignored", "partitions", "partitions_unchanged", "quality")


@pytest.fixture(scope="module")
def spark():
    from pyspark.sql import SparkSession

    session = configure(SparkSession.builder.master("local[2]").appName("orders-tests")
                        .config("spark.ui.enabled", "false")
                        .config("spark.sql.shuffle.partitions", "4")).getOrCreate()
    session.sparkContext.setLogLevel("ERROR")
    yield session
    session.stop()


class Both:
    """Runs the shell job (moto) and the Spark job (local files) on the same input."""

    def __init__(self, s3, spark, tmp_path):
        self.s3, self.spark = s3, spark
        self.raw, self.curated = tmp_path / "raw", tmp_path / "curated"

    def put(self, key, body):
        put(self.s3, key, body)
        path = self.raw / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body.encode() if isinstance(body, str) else body)

    def run(self, prefix, run_id, **kw):
        shell = spark = None
        try:
            shell = run_job(self.s3, JobConfig(raw_bucket=RAW, raw_prefix=prefix, curated_bucket=CURATED,
                                               run_id=run_id, **kw))
        except RejectThresholdExceeded as exc:
            shell = exc.manifest
        try:
            spark = run_spark_job(self.spark, SparkJobConfig(
                raw_root=self.raw.as_uri(), raw_prefix=prefix, curated_root=self.curated.as_uri(),
                run_id=run_id, **kw))
        except SparkRejectThresholdExceeded as exc:
            spark = exc.manifest
        return shell, spark

    def shell_rows(self):
        out = {}
        for day in storage.list_partitions(self.s3, CURATED, "curated/orders"):
            orders, _ = storage.read_partition(self.s3, CURATED, "curated/orders", day)
            out[day.isoformat()] = sorted(orders, key=lambda o: o.order_id)
        return out

    def spark_rows(self):
        out = {}
        base = self.curated / "curated" / "orders"
        for part in sorted(base.glob("dt=*")) if base.exists() else []:
            orders = []
            for f in sorted(part.glob("*.parquet")):
                orders.extend(storage.table_to_orders(pq.read_table(f)))
            if orders:
                out[part.name[3:]] = sorted(orders, key=lambda o: o.order_id)
        return out

    def assert_same(self, shell, spark):
        for name in COMPARED:
            assert getattr(spark, name) == getattr(shell, name), name
        assert self.spark_rows() == self.shell_rows()


@pytest.fixture
def both(s3, spark, tmp_path):
    return Both(s3, spark, tmp_path)


def test_sample_days_match_the_shell_job(both):
    for path in sorted((ROOT / "sample-data").rglob("*.csv")):
        both.put(path.relative_to(ROOT / "sample-data").as_posix(), path.read_bytes())
    for day in ("2026-12-24", "2026-12-25"):
        shell, spark = both.run(f"orders/ingest_date={day}/", f"demo-{day}", max_reject_ratio=0.2)
        both.assert_same(shell, spark)
    assert spark.orders_moved == 1 and spark.partitions == {"2026-12-24": 11, "2026-12-25": 4}
    assert "2026-12-24" in both.spark_rows() and "A-1015" in {o.order_id for o in both.spark_rows()["2026-12-25"]}


def test_rerun_changes_nothing(both):
    both.put("in/a.csv", HEADER + "o-1,c-1,2026-12-24T10:00:00Z,paid,USD,1.00,2026-12-24T10:00:00Z,US\n")
    both.run("in/", "r1")
    files = sorted(p.name for p in both.curated.rglob("*.parquet"))
    shell, spark = both.run("in/", "r2")
    both.assert_same(shell, spark)
    assert spark.partitions == {} and spark.partitions_unchanged == ["2026-12-24"]
    assert sorted(p.name for p in both.curated.rglob("*.parquet")) == files


def test_ties_duplicates_stale_moves_and_emptied_partitions(both):
    both.put("a/1.csv", HEADER
             + "o-1,c-1,2026-12-24T10:00:00Z,placed,USD,1.00,2026-12-24T10:00:00Z,US\n"
             + "o-2,c-1,2026-12-24T11:00:00Z,placed,USD,2.00,2026-12-24T15:00:00Z,US\n"
             + "o-3,c-1,2026-12-26T11:00:00Z,placed,USD,3.00,2026-12-26T11:00:00Z,US\n")
    both.assert_same(*both.run("a/", "r1"))
    both.put("b/1.csv", HEADER
             # same updated_at, different status: the later line wins and replaces the stored row
             + "o-1,c-1,2026-12-24T10:00:00Z,paid,USD,1.00,2026-12-24T10:00:00Z,US\n"
             + "o-1,c-1,2026-12-24T10:00:00Z,shipped,USD,1.00,2026-12-24T10:00:00Z,US\n"
             # an older version that would move o-2 to the 23rd: ignored
             + "o-2,c-1,2026-12-23T11:00:00Z,placed,USD,2.00,2026-12-24T09:00:00Z,US\n"
             # o-3 moves to the 25th, emptying the 26th
             + "o-3,c-1,2026-12-25T11:00:00Z,paid,USD,3.00,2026-12-26T12:00:00Z,US\n")
    shell, spark = both.run("b/", "r2")
    both.assert_same(shell, spark)
    assert (spark.orders_moved, spark.stale_versions_ignored, spark.duplicates_dropped) == (1, 1, 1)
    assert spark.partitions == {"2026-12-24": 2, "2026-12-25": 1, "2026-12-26": 0}
    assert not list((both.curated / "curated" / "orders").glob("dt=2026-12-26"))
    assert sorted(k.split("/")[2] for k in spark.written_keys) == ["dt=2026-12-24", "dt=2026-12-25"]
    assert sorted(k.split("/")[2] for k in spark.replaced_keys) == ["dt=2026-12-24", "dt=2026-12-26"]
    assert all(k.endswith(".parquet") for k in spark.written_keys + spark.replaced_keys)


def test_reject_threshold_leaves_curated_alone_and_quarantines(both):
    both.put("in/a.csv", HEADER + "o-1,c-1,2026-12-24T10:00:00,paid,USD,-1,2026-12-24T10:00:00Z,US\n")
    both.put("in/b.csv.gz", __import__("gzip").compress(
        (HEADER + "o-2,c-1,2026-12-24T10:00:00Z,paid,USD,1.00,2026-12-24T10:00:00Z,US\n").encode()))
    shell, spark = both.run("in/", "r1")
    both.assert_same(shell, spark)
    assert spark.status == "failed_reject_threshold" and spark.quality["rejects_by_column"] == {
        "amount": 1, "order_ts": 1}
    assert not (both.curated / "curated").exists()
    lines = [json.loads(line) for f in (both.curated / "quarantine").rglob("part-*") for line in f.read_text().splitlines()]
    assert [r["line"] for r in lines] == [2] and lines[0]["source_key"] == "in/a.csv"
    manifest = json.loads((both.curated / "_manifests" / "orders" / "r1.json").read_text())
    assert manifest["status"] == "failed_reject_threshold" and manifest["quarantine_key"] == "quarantine/orders/run_id=r1/"


def test_no_input(both, spark, tmp_path):
    (tmp_path / "raw" / "empty").mkdir(parents=True)
    (tmp_path / "raw" / "empty" / "_SUCCESS").write_text("")
    m = run_spark_job(spark, SparkJobConfig(raw_root=(tmp_path / "raw").as_uri(), raw_prefix="empty/",
                                            curated_root=(tmp_path / "curated").as_uri(), run_id="r1"))
    assert m.status == "no_input" and m.input_keys == []


def test_spark_output_is_readable_by_the_shell_job(both, spark):
    """Switching a table from the Spark job back to the shell job keeps working."""
    both.put("in/a.csv", HEADER + "o-1,c-1,2026-12-24T10:00:00Z,paid,USD,1.00,2026-12-24T10:00:00Z,US\n")
    run_spark_job(spark, SparkJobConfig(raw_root=both.raw.as_uri(), raw_prefix="in/",
                                        curated_root=both.curated.as_uri(), run_id="r1"))
    for f in (both.curated / "curated").rglob("*.parquet"):
        table = pq.read_table(f)
        assert table.schema.field("order_ts").type == storage.ORDER_SCHEMA.field("order_ts").type
        assert table.schema.field("amount").type == storage.ORDER_SCHEMA.field("amount").type
        put(both.s3, f.relative_to(both.curated).as_posix(), f.read_bytes(), bucket=CURATED)
    orders, _ = storage.read_partition(both.s3, CURATED, "curated/orders", date(2026, 12, 24))
    assert [(o.order_id, o.run_id) for o in orders] == [("o-1", "r1")]


def test_config_validation():
    with pytest.raises(ValueError):
        SparkJobConfig(raw_root="s3://r", raw_prefix="/", curated_root="s3://c")
    with pytest.raises(ValueError):
        SparkJobConfig(raw_root="s3://r", raw_prefix="x/", curated_root="s3://c", max_reject_ratio=2)
    assert SparkJobConfig(raw_root="s3://r/", raw_prefix="x/", curated_root="s3://c").uri("s3://r/", "a/", "b") == "s3://r/a/b"
