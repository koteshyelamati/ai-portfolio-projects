import io
import json

import pytest

from pipeline import athena_check
from pipeline.athena_check import CheckError, check, count_query, run_query
from pipeline.job import JobConfig, run_job

from .conftest import CURATED, RAW, put


class FakeAthena:
    """Just enough of the Athena client: states to step through and result pages."""

    def __init__(self, rows=(), states=("RUNNING", "SUCCEEDED"), page_size=2, reason=""):
        self.states = list(states)
        self.rows = [["dt", "row_count"]] + [list(r) for r in rows]
        self.page_size, self.reason = page_size, reason
        self.started, self.stopped, self.pages = [], [], 0

    def start_query_execution(self, **kw):
        self.started.append(kw)
        return {"QueryExecutionId": "q-1"}

    def get_query_execution(self, QueryExecutionId):
        state = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        status = {"State": state}
        if self.reason:
            status["StateChangeReason"] = self.reason
        return {"QueryExecution": {"Status": status}}

    def stop_query_execution(self, QueryExecutionId):
        self.stopped.append(QueryExecutionId)

    def get_query_results(self, QueryExecutionId, NextToken=None):
        start = int(NextToken or 0)
        chunk = self.rows[start:start + self.page_size]
        self.pages += 1
        page = {"ResultSet": {"Rows": [{"Data": [{"VarCharValue": v} for v in r]} for r in chunk]}}
        if start + self.page_size < len(self.rows):
            page["NextToken"] = str(start + self.page_size)
        return page


NO_WAIT = {"sleep": lambda s: None}


def manifest(partitions, status="succeeded"):
    return {"run_id": "r1", "status": status, "partitions": partitions}


def test_count_query_validates_names_and_days():
    q = count_query("orders_pipeline", "orders", ["2026-12-25", "2026-12-24"])
    assert q == ('SELECT dt, count(*) AS row_count FROM "orders_pipeline"."orders" '
                 "WHERE dt IN ('2026-12-24', '2026-12-25') GROUP BY dt")
    for bad in (("orders-db", "orders", ["2026-12-24"]), ("db", 'orders"; DROP', ["2026-12-24"]),
                ("db", "orders", ["2026-12-24' OR '1'='1"]), ("db", "orders", ["2026-02-30"]), ("db", "orders", [])):
        with pytest.raises(CheckError):
            count_query(*bad)


def test_run_query_polls_and_pages_without_the_header():
    athena = FakeAthena(rows=[("2026-12-24", "3"), ("2026-12-25", "1"), ("2026-12-26", "7")],
                        states=("QUEUED", "RUNNING", "SUCCEEDED"))
    query_id, rows = run_query(athena, "SELECT 1", "db", "wg", output_location="s3://out/", **NO_WAIT)
    assert query_id == "q-1" and athena.pages == 2
    assert rows == [["2026-12-24", "3"], ["2026-12-25", "1"], ["2026-12-26", "7"]]
    assert athena.started[0]["ResultConfiguration"] == {"OutputLocation": "s3://out/"}
    assert athena.started[0]["WorkGroup"] == "wg"


def test_run_query_reports_failures_and_stops_on_timeout():
    with pytest.raises(CheckError, match="failed: TABLE_NOT_FOUND"):
        run_query(FakeAthena(states=("FAILED",), reason="TABLE_NOT_FOUND"), "q", "db", "wg", **NO_WAIT)
    ticks = iter(range(100))
    athena = FakeAthena(states=("RUNNING",))
    with pytest.raises(CheckError, match="did not finish within 3s"):
        run_query(athena, "q", "db", "wg", timeout_s=3, clock=lambda: next(ticks), **NO_WAIT)
    assert athena.stopped == ["q-1"]


def test_check_matches_and_treats_an_emptied_partition_as_zero():
    athena = FakeAthena(rows=[("2026-12-24", "3")])
    result = check(manifest({"2026-12-24": 3, "2026-12-25": 0}), athena, "db", "orders", "wg", **NO_WAIT)
    assert result.ok and result.actual == {"2026-12-24": 3}


def test_check_reports_each_mismatch():
    athena = FakeAthena(rows=[("2026-12-24", "2"), ("2026-12-25", "5")])
    result = check(manifest({"2026-12-24": 3, "2026-12-25": 5}), athena, "db", "orders", "wg", **NO_WAIT)
    assert result.mismatches == {"2026-12-24": {"expected": 3, "actual": 2}}


def test_check_refuses_runs_with_nothing_to_check():
    with pytest.raises(CheckError, match="failed_reject_threshold"):
        check(manifest({}, status="failed_reject_threshold"), FakeAthena(), "db", "orders", "wg")
    with pytest.raises(CheckError, match="rewrote no partitions"):
        check(manifest({}), FakeAthena(), "db", "orders", "wg")


def test_cli_against_a_real_run_manifest(s3):
    put(s3, "in/a.csv", "order_id,customer_id,order_ts,status,currency,amount,updated_at\n"
        "o-1,c-1,2026-12-24T10:00:00Z,paid,USD,1.00,2026-12-24T10:00:00Z\n"
        "o-2,c-1,2026-12-24T11:00:00Z,paid,USD,1.00,2026-12-24T11:00:00Z\n")
    run_job(s3, JobConfig(raw_bucket=RAW, raw_prefix="in/", curated_bucket=CURATED, run_id="r1"))
    args = ["--curated-bucket", CURATED, "--run-id", "r1", "--database", "orders_pipeline"]

    out, err = io.StringIO(), io.StringIO()
    assert athena_check.main(args, s3=s3, athena=FakeAthena(rows=[("2026-12-24", "2")], states=("SUCCEEDED",)),
                             out=out, err=err) == 0
    assert json.loads(out.getvalue())["ok"] is True

    out, err = io.StringIO(), io.StringIO()
    assert athena_check.main(args, s3=s3, athena=FakeAthena(rows=[("2026-12-24", "1")], states=("SUCCEEDED",)),
                             out=out, err=err) == 1
    assert json.loads(out.getvalue())["mismatches"] == {"2026-12-24": {"expected": 2, "actual": 1}}
    assert "1 partition(s) differ" in err.getvalue()

    err = io.StringIO()
    missing = ["--curated-bucket", CURATED, "--run-id", "nope", "--database", "orders_pipeline"]
    assert athena_check.main(missing, s3=s3, athena=FakeAthena(), out=io.StringIO(), err=err) == 2
    assert "no manifest" in err.getvalue()
