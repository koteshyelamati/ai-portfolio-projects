"""AWS Glue 5.0 (Spark) entry point for the orders pipeline.

Takes the same job arguments as the Python shell job (``--raw_bucket``,
``--raw_prefix`` with ``{yesterday}``, ``--curated_bucket`` …) and runs
``pipeline.spark_job`` on the job's Spark session. A failed reject guard raises,
which marks the Glue run FAILED and reaches the failure topic.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from typing import Dict, Optional, Sequence

REQUIRED = ["raw_bucket", "raw_prefix", "curated_bucket"]
OPTIONAL = ["curated_prefix", "quarantine_prefix", "manifest_prefix", "max_reject_ratio", "run_id"]


def options(argv: Sequence[str]) -> Dict[str, str]:
    """Required and optional job arguments, via Glue's parser when it is there."""
    present = [n for n in OPTIONAL if f"--{n}" in argv]
    try:
        from awsglue.utils import getResolvedOptions  # type: ignore[import-not-found]
    except ImportError:
        getResolvedOptions = None
    if getResolvedOptions is not None:  # pragma: no cover - only inside Glue
        return getResolvedOptions(list(argv), REQUIRED + present)
    found: Dict[str, str] = {}
    args = list(argv[1:])
    for i, arg in enumerate(args):
        if arg.startswith("--") and arg[2:] in REQUIRED + OPTIONAL and i + 1 < len(args):
            found[arg[2:]] = args[i + 1]
    missing = [n for n in REQUIRED if n not in found]
    if missing:
        raise SystemExit(f"missing job arguments: {', '.join('--' + n for n in missing)}")
    return found


def config_from_options(opts: Dict[str, str], now: Optional[datetime] = None):
    from pipeline.job import resolve_prefix
    from pipeline.spark_job import SparkJobConfig

    extra = {name: opts[name] for name in ("curated_prefix", "quarantine_prefix", "manifest_prefix", "run_id")
             if opts.get(name)}
    if opts.get("max_reject_ratio"):
        extra["max_reject_ratio"] = float(opts["max_reject_ratio"])
    return SparkJobConfig(
        raw_root=f"s3://{opts['raw_bucket']}",
        raw_prefix=resolve_prefix(opts["raw_prefix"], now or datetime.now(timezone.utc)),
        curated_root=f"s3://{opts['curated_bucket']}",
        **extra,
    )


def main(argv: Sequence[str] = tuple(sys.argv)) -> int:  # pragma: no cover - needs Glue
    from awsglue.context import GlueContext  # type: ignore[import-not-found]
    from pyspark.context import SparkContext

    from pipeline.spark_job import run_spark_job

    spark = GlueContext(SparkContext.getOrCreate()).spark_session
    manifest = run_spark_job(spark, config_from_options(options(argv)))
    print(json.dumps({"run_id": manifest.run_id, "status": manifest.status, "partitions": manifest.partitions}))
    return 0


if __name__ == "__main__":  # pragma: no cover
    main()
