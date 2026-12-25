import importlib.util
import json
from pathlib import Path

import pytest

from .conftest import CURATED, RAW, put

spec = importlib.util.spec_from_file_location("orders_job", Path(__file__).resolve().parents[1] / "glue" / "orders_job.py")
orders_job = importlib.util.module_from_spec(spec)
spec.loader.exec_module(orders_job)

GLUE_ARGV = [
    "orders_job.py", "--JOB_NAME", "orders-curate", "--job-bookmark-option", "job-bookmark-disable",
    "--raw_bucket", RAW, "--raw_prefix", "in/", "--curated_bucket", CURATED, "--max_reject_ratio", "0.2",
]


def test_maps_glue_arguments_and_ignores_glue_own():
    assert orders_job.to_cli_args(GLUE_ARGV) == [
        "--raw-bucket", RAW, "--raw-prefix", "in/", "--curated-bucket", CURATED, "--max-reject-ratio", "0.2",
    ]


def test_missing_required_argument_fails_clearly():
    with pytest.raises(SystemExit, match="--curated_bucket"):
        orders_job.to_cli_args(["x", "--raw_bucket", RAW, "--raw_prefix", "in/"])


def test_runs_the_job(s3, monkeypatch, capsys):
    import pipeline.job

    put(s3, "in/a.csv", "order_id,customer_id,order_ts,status,currency,amount,updated_at\n"
        "o-1,c-1,2026-12-24T10:00:00Z,paid,USD,1.00,2026-12-24T10:00:00Z\n")
    real_main = pipeline.job.main
    monkeypatch.setattr(pipeline.job, "main", lambda argv: real_main(argv, s3=s3))
    assert orders_job.main(GLUE_ARGV) == 0
    assert json.loads(capsys.readouterr().out)["partitions"] == {"2026-12-24": 1}


spark_spec = importlib.util.spec_from_file_location(
    "orders_spark_job", Path(__file__).resolve().parents[1] / "glue" / "orders_spark_job.py")
orders_spark_job = importlib.util.module_from_spec(spark_spec)
spark_spec.loader.exec_module(orders_spark_job)


def test_spark_entry_builds_the_config_from_glue_arguments():
    from datetime import datetime, timezone

    argv = ["x", "--JOB_NAME", "j", "--raw_bucket", RAW, "--raw_prefix", "orders/ingest_date={yesterday}/",
            "--curated_bucket", CURATED, "--max_reject_ratio", "0.25", "--TempDir", "s3://tmp/"]
    config = orders_spark_job.config_from_options(
        orders_spark_job.options(argv), now=datetime(2026, 12, 25, 2, 17, tzinfo=timezone.utc))
    assert (config.raw_root, config.curated_root) == (f"s3://{RAW}", f"s3://{CURATED}")
    assert config.raw_prefix == "orders/ingest_date=2026-12-24/"
    assert config.max_reject_ratio == 0.25 and config.curated_prefix == "curated/orders"
    with pytest.raises(SystemExit, match="--curated_bucket"):
        orders_spark_job.options(["x", "--raw_bucket", RAW, "--raw_prefix", "in/"])
