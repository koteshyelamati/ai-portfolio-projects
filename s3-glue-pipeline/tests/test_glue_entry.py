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
