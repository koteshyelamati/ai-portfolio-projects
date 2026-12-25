"""Run the pipeline end to end on sample-data/ against an in-process S3 (moto).

    python scripts/demo.py

Day 1 loads two raw files (with a duplicate update and three bad rows), day 2
upserts status changes, re-sends one unchanged row and corrects one order's
order_ts into the next day (the order moves partitions). Prints each run's
manifest and the curated rows per partition. Needs the dev requirements.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import boto3
import pyarrow.parquet as pq
from moto import mock_aws

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pipeline import storage  # noqa: E402
from pipeline.job import JobConfig, run_job  # noqa: E402

RAW, CURATED = "demo-raw", "demo-curated"


def main() -> int:
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1", aws_access_key_id="demo", aws_secret_access_key="demo")
        s3.create_bucket(Bucket=RAW)
        s3.create_bucket(Bucket=CURATED)
        for path in sorted((ROOT / "sample-data").rglob("*.csv")):
            s3.upload_file(str(path), RAW, path.relative_to(ROOT / "sample-data").as_posix())

        for day in ("2026-12-24", "2026-12-25"):
            config = JobConfig(raw_bucket=RAW, raw_prefix=f"orders/ingest_date={day}/", curated_bucket=CURATED,
                               max_reject_ratio=0.2, run_id=f"demo-{day}")
            manifest = run_job(s3, config)
            summary = {k: getattr(manifest, k) for k in
                       ("run_id", "status", "rows_valid", "rows_rejected", "duplicates_dropped", "orders_moved",
                        "partitions", "quality")}
            print(f"== ingest {day}\n{json.dumps(summary, indent=2)}")
            if manifest.quarantine_key:
                body = s3.get_object(Bucket=CURATED, Key=manifest.quarantine_key)["Body"].read().decode()
                for line in body.splitlines():
                    reject = json.loads(line)
                    print(f"   rejected {reject['source_key'].rsplit('/', 1)[-1]}:{reject['line']}: {'; '.join(reject['reasons'])}")

        print("== curated")
        for key in storage.list_keys(s3, CURATED, "curated/orders/", (".parquet",)):
            table = pq.read_table(io.BytesIO(s3.get_object(Bucket=CURATED, Key=key)["Body"].read()))
            print(key)
            for row in table.select(["order_id", "status", "amount", "currency", "run_id"]).to_pylist():
                print(f"   {row['order_id']}  {row['status']:<9} {row['amount']:>8} {row['currency']}  {row['run_id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
