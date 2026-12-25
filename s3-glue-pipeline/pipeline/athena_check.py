"""Check what Athena sees against what a run says it wrote.

    python -m pipeline.athena_check --curated-bucket CURATED --run-id RUN \
        --database orders_pipeline --workgroup orders-pipeline-checks

Reads the run's manifest, counts rows per ``dt`` in Athena for the partitions the
run rewrote, and compares them with the manifest's ``partitions``. A mismatch means
the catalog table, the projection or the files disagree with the job (or a later
run has changed those partitions since; check the newest run).

Exit codes: 0 counts match, 1 mismatch, 2 nothing to check / bad arguments / the
query failed or timed out.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Optional, Sequence, TextIO

from . import storage
from .job import DEFAULT_MANIFEST_PREFIX

_NAME = re.compile(r"[A-Za-z0-9_]{1,255}")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
DONE = {"SUCCEEDED", "FAILED", "CANCELLED"}


class CheckError(RuntimeError):
    """The check could not run (exit 2)."""


@dataclass
class CheckResult:
    run_id: str
    query_execution_id: str
    expected: dict[str, int]
    actual: dict[str, int]
    mismatches: dict[str, dict[str, int]] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.mismatches


def count_query(database: str, table: str, days: Sequence[str]) -> str:
    """The row-count query. Names and days are validated, never passed through as-is."""
    for name in (database, table):
        if not _NAME.fullmatch(name):
            raise CheckError(f"invalid Athena name {name!r}")
    for day in days:
        try:
            if not _DAY.fullmatch(day):
                raise ValueError(day)
            date.fromisoformat(day)  # a real calendar day
        except ValueError:
            raise CheckError(f"invalid partition {day!r}") from None
    if not days:
        raise CheckError("no partitions to check")
    listed = ", ".join(f"'{d}'" for d in sorted(days))
    return f'SELECT dt, count(*) AS row_count FROM "{database}"."{table}" WHERE dt IN ({listed}) GROUP BY dt'


def run_query(
    athena, query: str, database: str, workgroup: str, output_location: Optional[str] = None,
    timeout_s: float = 300.0, poll_s: float = 1.0,
    sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
) -> tuple[str, list[list[Optional[str]]]]:
    """Run a query to completion; returns its execution id and data rows (no header)."""
    kwargs = {"QueryString": query, "QueryExecutionContext": {"Database": database}, "WorkGroup": workgroup}
    if output_location:
        kwargs["ResultConfiguration"] = {"OutputLocation": output_location}
    query_id = athena.start_query_execution(**kwargs)["QueryExecutionId"]
    deadline = clock() + timeout_s
    while True:
        status = athena.get_query_execution(QueryExecutionId=query_id)["QueryExecution"]["Status"]
        if status["State"] in DONE:
            break
        if clock() >= deadline:
            athena.stop_query_execution(QueryExecutionId=query_id)
            raise CheckError(f"query {query_id} did not finish within {timeout_s:.0f}s (stopped)")
        sleep(poll_s)
    if status["State"] != "SUCCEEDED":
        reason = status.get("StateChangeReason", "no reason given")
        raise CheckError(f"query {query_id} {status['State'].lower()}: {reason}")

    rows: list[list[Optional[str]]] = []
    token = None
    first_page = True
    while True:
        kwargs = {"QueryExecutionId": query_id}
        if token:
            kwargs["NextToken"] = token
        page = athena.get_query_results(**kwargs)
        page_rows = [[c.get("VarCharValue") for c in r["Data"]] for r in page["ResultSet"]["Rows"]]
        rows.extend(page_rows[1:] if first_page else page_rows)  # the first row is the header
        first_page = False
        token = page.get("NextToken")
        if not token:
            return query_id, rows


def load_manifest(s3, bucket: str, run_id: str, prefix: str = DEFAULT_MANIFEST_PREFIX) -> dict:
    key = storage.join_key(prefix, f"{run_id}.json")
    try:
        return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
    except s3.exceptions.NoSuchKey as exc:
        raise CheckError(f"no manifest at s3://{bucket}/{key}") from exc


def check(manifest: dict, athena, database: str, table: str, workgroup: str, **query_kwargs) -> CheckResult:
    if manifest.get("status") != "succeeded":
        raise CheckError(f"run {manifest.get('run_id')} has status {manifest.get('status')!r}; nothing to check")
    expected = {d: int(n) for d, n in (manifest.get("partitions") or {}).items()}
    if not expected:
        raise CheckError(f"run {manifest['run_id']} rewrote no partitions; nothing to check")
    query_id, rows = run_query(athena, count_query(database, table, list(expected)), database, workgroup,
                               **query_kwargs)
    actual = {row[0]: int(row[1]) for row in rows if row[0] is not None}
    result = CheckResult(manifest["run_id"], query_id, expected, actual)
    for day in sorted(set(expected) | set(actual)):
        want, got = expected.get(day, 0), actual.get(day, 0)  # an emptied partition has no rows
        if want != got:
            result.mismatches[day] = {"expected": want, "actual": got}
    return result


def main(argv: Sequence[str] | None = None, s3=None, athena=None, out: TextIO | None = None,
         err: TextIO | None = None) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    parser = argparse.ArgumentParser(prog="pipeline.athena_check", description=__doc__.split("\n\n")[0])
    parser.add_argument("--curated-bucket", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--manifest-prefix", default=DEFAULT_MANIFEST_PREFIX)
    parser.add_argument("--database", required=True)
    parser.add_argument("--table", default="orders")
    parser.add_argument("--workgroup", default="primary")
    parser.add_argument("--output-location", help="s3://… for results if the workgroup doesn't set one")
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--region")
    args = parser.parse_args(argv)
    if s3 is None or athena is None:  # pragma: no cover - real AWS
        import boto3

        s3 = s3 or boto3.client("s3", region_name=args.region)
        athena = athena or boto3.client("athena", region_name=args.region)
    try:
        manifest = load_manifest(s3, args.curated_bucket, args.run_id, args.manifest_prefix)
        result = check(manifest, athena, args.database, args.table, args.workgroup,
                       output_location=args.output_location, timeout_s=args.timeout)
    except CheckError as exc:
        print(f"check failed: {exc}", file=err)
        return 2
    print(json.dumps({"run_id": result.run_id, "query_execution_id": result.query_execution_id, "ok": result.ok,
                      "expected": result.expected, "actual": result.actual, "mismatches": result.mismatches},
                     indent=2), file=out)
    if not result.ok:
        print(f"{len(result.mismatches)} partition(s) differ from the manifest", file=err)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
