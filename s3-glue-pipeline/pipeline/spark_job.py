"""The same job on Spark (AWS Glue 5.0 / Spark 3.5), for days too big for one machine.

Rows are parsed and validated on the executors with ``transform.parse_csv``, so the
rules and reject reasons are the ones the Python shell job uses. De-duplication and
the upsert tie rules are written as Spark expressions that match
``transform.latest_by_order`` and ``transform.upsert``:

* within the input, the latest ``updated_at`` wins, then the later file / line;
* against the stored row, a newer ``updated_at`` wins; on a tie the incoming row wins
  only if its business fields differ, so an unchanged re-send keeps its lineage.

Instead of the order index, the job joins the incoming orders with the
``order_id`` / ``dt`` of the whole curated table (Parquet reads only those columns),
so an order that moves day is taken out of its old partition. Only the partitions
that change are rewritten (dynamic partition overwrite); a partition whose last
order moved away is deleted. The Spark job does not update the order index: if a
table is switched back to the Python shell job, run ``python -m pipeline.order_index``
first.

Paths are Hadoop URIs, so the same code runs on ``s3://`` in Glue and ``file://`` in
tests.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable

from . import storage
from .job import DEFAULT_CURATED_PREFIX, DEFAULT_MANIFEST_PREFIX, DEFAULT_QUARANTINE_PREFIX, Manifest, new_run_id
from .transform import Order, parse_csv

BUSINESS = ("customer_id", "order_ts", "status", "currency", "amount", "country")
SPARK_CONF = {
    "spark.sql.session.timeZone": "UTC",
    "spark.sql.sources.partitionOverwriteMode": "dynamic",
    "spark.sql.sources.partitionColumnTypeInference.enabled": "false",  # keep dt a string
    "spark.sql.parquet.outputTimestampType": "TIMESTAMP_MICROS",  # not INT96: pyarrow reads it as UTC
    "spark.sql.parquet.compression.codec": "snappy",
    "mapreduce.fileoutputcommitter.marksuccessfuljobs": "false",
}


class RejectThresholdExceeded(RuntimeError):
    def __init__(self, manifest: Manifest):
        super().__init__(manifest.message)
        self.manifest = manifest


@dataclass(frozen=True)
class SparkJobConfig:
    raw_root: str  # s3://raw-bucket or file:///tmp/raw — keys are relative to this
    raw_prefix: str
    curated_root: str
    curated_prefix: str = DEFAULT_CURATED_PREFIX
    quarantine_prefix: str = DEFAULT_QUARANTINE_PREFIX
    manifest_prefix: str = DEFAULT_MANIFEST_PREFIX
    max_reject_ratio: float = 0.1
    run_id: str = ""

    def __post_init__(self) -> None:
        if not self.raw_prefix.strip("/"):
            raise ValueError("raw_prefix must not be empty (it would read the whole bucket)")
        if not 0.0 <= self.max_reject_ratio <= 1.0:
            raise ValueError("max_reject_ratio must be between 0 and 1")
        if self.run_id and not all(c.isalnum() or c in "-_" for c in self.run_id):
            raise ValueError("run_id may only contain letters, digits, '-' and '_'")

    def uri(self, root: str, *parts: str) -> str:
        return root.rstrip("/") + "/" + storage.join_key(*parts)


def configure(builder):
    """Apply the settings the job relies on to a SparkSession builder."""
    for key, value in SPARK_CONF.items():
        builder = builder.config(key, value)
    return builder


# --- Hadoop file system helpers (work for s3:// in Glue and file:// locally) --------

class _FS:
    def __init__(self, spark):
        self._jvm = spark.sparkContext._jvm
        self._conf = spark.sparkContext._jsc.hadoopConfiguration()

    def _path(self, uri: str):
        return self._jvm.org.apache.hadoop.fs.Path(uri)

    def _fs(self, uri: str):
        return self._path(uri).getFileSystem(self._conf)

    def qualified(self, uri: str) -> str:
        return self._fs(uri).makeQualified(self._path(uri)).toString()

    def list_files(self, uri: str) -> list[str]:
        fs, path = self._fs(uri), self._path(uri)
        if not fs.exists(path):
            return []
        found = []
        files = fs.listFiles(path, True)
        while files.hasNext():
            found.append(files.next().getPath().toString())
        return sorted(found)

    def write_text(self, uri: str, text: str) -> None:
        stream = self._fs(uri).create(self._path(uri), True)
        try:
            stream.write(bytearray(text.encode()))
        finally:
            stream.close()

    def delete(self, uri: str) -> None:
        self._fs(uri).delete(self._path(uri), True)


def _relative(qualified_root: str, path: str) -> str:
    return path[len(qualified_root):].lstrip("/") if path.startswith(qualified_root) else path


# --- executor side ------------------------------------------------------------------

def _parse_file(item):
    """(key, bytes) → ("ok", row) / ("bad", reject json) records, on an executor."""
    key, data = item
    if key.endswith(".gz"):
        import gzip

        data = gzip.decompress(data)
    orders, rejects = parse_csv(bytes(data), key)
    for o in orders:
        yield ("ok", (o.order_id, o.customer_id, o.order_ts, o.status, o.currency, o.amount, o.updated_at,
                      o.country, o.source_key, o.source_line, o.order_date.isoformat()))
    for r in rejects:
        yield ("bad", json.dumps(r.to_json(), ensure_ascii=False))


def _incoming_schema():
    from pyspark.sql import types as T

    return T.StructType([
        T.StructField("order_id", T.StringType(), False),
        T.StructField("customer_id", T.StringType(), False),
        T.StructField("order_ts", T.TimestampType(), False),
        T.StructField("status", T.StringType(), False),
        T.StructField("currency", T.StringType(), False),
        T.StructField("amount", T.DecimalType(12, 2), False),
        T.StructField("updated_at", T.TimestampType(), False),
        T.StructField("country", T.StringType(), True),
        T.StructField("source_key", T.StringType(), False),
        T.StructField("source_line", T.IntegerType(), False),
        T.StructField("dt", T.StringType(), False),
    ])


# --- the job ------------------------------------------------------------------------

def run_spark_job(spark, config: SparkJobConfig,
                  now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> Manifest:
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    for key, value in SPARK_CONF.items():
        if not key.startswith("mapreduce."):
            spark.conf.set(key, value)
    spark.sparkContext._jsc.hadoopConfiguration().set("mapreduce.fileoutputcommitter.marksuccessfuljobs", "false")
    fs = _FS(spark)
    started = now()
    run_id = config.run_id or new_run_id(started)
    raw_uri = config.uri(config.raw_root, config.raw_prefix)
    manifest = Manifest(run_id=run_id, status="succeeded", started_at=started.isoformat(), raw=raw_uri)
    manifest_uri = config.uri(config.curated_root, config.manifest_prefix, f"{run_id}.json")

    def finish(status: str, message: str = "") -> Manifest:
        manifest.status, manifest.message = status, message
        manifest.finished_at = now().isoformat()
        fs.write_text(manifest_uri, json.dumps(asdict(manifest), indent=2, sort_keys=True, default=str))
        return manifest

    raw_root = fs.qualified(config.raw_root)
    files = [p for p in fs.list_files(raw_uri) if p.endswith(storage.RAW_SUFFIXES)]
    manifest.input_keys = [_relative(raw_root, p) for p in files]
    if not files:
        return finish("no_input", "no .csv or .csv.gz objects under the raw prefix")

    sc = spark.sparkContext
    by_path = dict(zip(files, manifest.input_keys))
    records = (sc.binaryFiles(",".join(files))
               .map(lambda kv: (by_path.get(kv[0], _relative(raw_root, kv[0])), kv[1]))
               .flatMap(_parse_file)
               .persist())
    rejects = records.filter(lambda r: r[0] == "bad").map(lambda r: r[1])
    incoming = spark.createDataFrame(records.filter(lambda r: r[0] == "ok").map(lambda r: r[1]), _incoming_schema())

    counts = records.map(lambda r: r[0]).countByValue()
    valid, rejected = counts.get("ok", 0), counts.get("bad", 0)
    total = valid + rejected
    manifest.rows_valid, manifest.rows_rejected = valid, rejected
    manifest.reject_ratio = round(rejected / total, 4) if total else 0.0
    if rejected:
        quarantine_dir = config.uri(config.curated_root, config.quarantine_prefix, f"run_id={run_id}")
        spark.createDataFrame(rejects.map(lambda line: (line,)), "value string").coalesce(1) \
            .write.mode("overwrite").text(quarantine_dir)
        manifest.quarantine_key = storage.join_key(config.quarantine_prefix, f"run_id={run_id}") + "/"
    reject_columns = _reject_columns(rejects)
    if manifest.reject_ratio > config.max_reject_ratio:
        manifest.quality = _quality(spark, None, reject_columns)
        finish("failed_reject_threshold",
               f"{rejected} of {total} rows rejected ({manifest.reject_ratio:.1%}), over the "
               f"{config.max_reject_ratio:.1%} limit; curated data was not changed")
        records.unpersist()
        raise RejectThresholdExceeded(manifest)

    # Latest version per order within the input (transform.latest_by_order).
    newest_first = Window.partitionBy("order_id").orderBy(
        F.col("updated_at").desc(), F.col("source_key").desc(), F.col("source_line").desc())
    latest = (incoming.withColumn("_rank", F.row_number().over(newest_first))
              .filter("_rank = 1").drop("_rank").persist())
    manifest.duplicates_dropped = valid - latest.count()

    curated_uri = config.uri(config.curated_root, config.curated_prefix)
    stored = _read_curated(spark, fs, curated_uri)

    # transform.upsert, per order, against the stored copy wherever it lives.
    s = stored.select(*[F.col(c).alias("s_" + c) for c in stored.columns])
    joined = latest.join(s, latest.order_id == s.s_order_id, "left")
    differs = F.lit(False)
    for c in BUSINESS:
        differs = differs | ~F.col(c).eqNullSafe(F.col("s_" + c))
    wins = (F.col("s_order_id").isNull() | (F.col("updated_at") > F.col("s_updated_at"))
            | ((F.col("updated_at") == F.col("s_updated_at")) & differs))
    decided = joined.withColumn("_wins", wins).withColumn(
        "_moved", F.col("s_dt").isNotNull() & (F.col("s_dt") != F.col("dt"))).persist()
    winners = decided.filter("_wins").select(*latest.columns).withColumn("run_id", F.lit(run_id))

    stats = decided.groupBy().agg(
        F.sum(F.when(F.col("_wins") & F.col("_moved"), 1).otherwise(0)).alias("moved"),
        F.sum(F.when(~F.col("_wins") & F.col("_moved"), 1).otherwise(0)).alias("stale"),
    ).first()
    manifest.orders_moved, manifest.stale_versions_ignored = int(stats.moved or 0), int(stats.stale or 0)
    manifest.quality = _quality(spark, decided.filter(F.col("_wins") | ~F.col("_moved")), reject_columns)

    win_days = {r.dt for r in winners.select("dt").distinct().collect()}
    left_days = {r.s_dt for r in decided.filter("_wins AND _moved").select("s_dt").distinct().collect()}
    affected = sorted(win_days | left_days)
    touched = {r.dt for r in latest.select("dt").distinct().collect()}
    # Like the shell job: days that got rows but needed no rewrite, if they exist at all.
    manifest.partitions_unchanged = sorted(
        d for d in touched - set(affected) if fs.list_files(f"{curated_uri}/dt={d}")
    )

    if affected:
        win_ids = winners.select("order_id")
        kept = (stored.filter(F.col("dt").isin(affected))
                .join(win_ids, "order_id", "left_anti"))
        columns = storage.COLUMNS + ["dt"]
        result = kept.select(*columns).unionByName(winners.select(*columns)).localCheckpoint(eager=True)
        sizes = {r.dt: r["count"] for r in result.groupBy("dt").count().collect()}
        manifest.partitions = {d: int(sizes.get(d, 0)) for d in affected}
        curated_root = fs.qualified(config.curated_root)
        before = {d: fs.list_files(f"{curated_uri}/dt={d}") for d in affected}
        if sizes:
            result.repartition("dt").write.mode("overwrite").partitionBy("dt").parquet(curated_uri)
        for d in affected:
            if d not in sizes:  # its last order moved away
                fs.delete(f"{curated_uri}/dt={d}")
        for d in affected:
            after = [p for p in fs.list_files(f"{curated_uri}/dt={d}") if p.endswith(".parquet")]
            manifest.written_keys.extend(_relative(curated_root, p) for p in after)
            manifest.replaced_keys.extend(_relative(curated_root, p) for p in before[d] if p not in after)
    records.unpersist()
    latest.unpersist()
    decided.unpersist()
    return finish("succeeded")


def _read_curated(spark, fs: _FS, curated_uri: str):
    from pyspark.sql import functions as F

    schema = _incoming_schema()
    if not any(p.endswith(".parquet") for p in fs.list_files(curated_uri)):
        return spark.createDataFrame([], schema).withColumn("run_id", F.lit("").cast("string"))
    stored = spark.read.option("basePath", curated_uri).parquet(curated_uri)
    return stored.select(*(storage.COLUMNS + ["dt"]))


def _reject_columns(rejects) -> dict[str, int]:
    def columns(line: str):
        return sorted({reason.split(":", 1)[0] for reason in json.loads(line)["reasons"]})

    return dict(sorted(rejects.flatMap(columns).countByValue().items()))


def _quality(spark, accepted, reject_columns: dict[str, int]) -> dict:
    """transform.quality_summary, computed with Spark aggregations."""
    from pyspark.sql import functions as F

    summary = {"orders": 0, "by_status": {}, "by_currency": {}, "amount_by_currency": {},
               "rejects_by_column": reject_columns}
    if accepted is None:
        return summary
    statuses = {r.status: r["count"] for r in accepted.groupBy("status").count().collect()}
    by_currency = accepted.groupBy("currency").agg(F.count("*").alias("n"), F.sum("amount").alias("total")).collect()
    summary["orders"] = sum(statuses.values())
    summary["by_status"] = dict(sorted(statuses.items()))
    summary["by_currency"] = {r.currency: r.n for r in sorted(by_currency, key=lambda r: r.currency)}
    summary["amount_by_currency"] = {
        r.currency: str(Decimal(r.total).quantize(Decimal("0.01"))) for r in sorted(by_currency, key=lambda r: r.currency)
    }
    return summary


__all__ = ["SparkJobConfig", "RejectThresholdExceeded", "configure", "run_spark_job", "Order"]
