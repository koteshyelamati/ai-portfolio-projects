from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from pipeline.transform import (
    Order,
    Reject,
    by_partition,
    latest_by_order,
    parse_amount,
    parse_csv,
    parse_timestamp,
    quality_summary,
    upsert,
    validate_row,
)

HEADER = "order_id,customer_id,order_ts,status,currency,amount,updated_at,country\n"


def csv_bytes(*rows: str, header: str = HEADER) -> bytes:
    return (header + "\n".join(rows) + "\n").encode()


def row(**overrides):
    base = {
        "order_id": "o-1", "customer_id": "c-1", "order_ts": "2026-12-24T10:00:00Z", "status": "placed",
        "currency": "usd", "amount": "19.90", "updated_at": "2026-12-24T10:00:00Z", "country": "us",
    }
    base.update(overrides)
    return base


def test_parse_timestamp_converts_to_utc_and_rejects_naive():
    assert parse_timestamp("2026-12-24T23:30:00-02:00") == datetime(2026, 12, 25, 1, 30, tzinfo=timezone.utc)
    assert parse_timestamp(" 2026-12-24T10:00:00z ") == datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="no time zone"):
        parse_timestamp("2026-12-24T10:00:00")
    with pytest.raises(ValueError, match="not an ISO 8601"):
        parse_timestamp("24/12/2026")


@pytest.mark.parametrize(
    "text, message",
    [("abc", "not a number"), ("NaN", "not a number"), ("Infinity", "not a number"), ("-1", "negative"),
     ("1.005", "more than 2 decimal"), ("10000000000", "too large")],
)
def test_parse_amount_rejects(text, message):
    with pytest.raises(ValueError, match=message):
        parse_amount(text)


def test_parse_amount_normalises_scale():
    assert parse_amount("5") == Decimal("5.00")
    assert str(parse_amount("1.50")) == "1.50"
    assert str(parse_amount("2.100")) == "2.10"  # trailing zeros aren't extra precision


def test_validate_row_normalises_codes():
    order = validate_row(row(status="Shipped", currency="eur", country=" de "), "k", 2)
    assert isinstance(order, Order)
    assert (order.status, order.currency, order.country) == ("shipped", "EUR", "DE")
    assert order.order_date == date(2026, 12, 24)
    assert validate_row(row(country=""), "k", 2).country is None


def test_validate_row_collects_every_reason():
    reject = validate_row(
        row(order_id="", status="lost", currency="dollars", amount="-3", country="USA",
            updated_at="2026-12-23T00:00:00Z"),
        "raw/a.csv", 7,
    )
    assert reject.source_key == "raw/a.csv" and reject.line == 7
    assert reject.reasons == (
        "order_id: missing",
        "amount: amount is negative",
        "status: unknown 'lost'",
        "currency: not a 3-letter code 'dollars'",
        "country: not a 2-letter code 'USA'",
        "updated_at: before order_ts",
    )
    assert reject.raw["status"] == "lost"


def test_validate_row_rejects_odd_ids():
    reject = validate_row(row(customer_id="c 1; drop"), "k", 2)
    assert reject.reasons == ("customer_id: invalid id 'c 1; drop'",)


def test_parse_csv_splits_good_and_bad_rows_with_line_numbers():
    data = csv_bytes(
        "o-1,c-1,2026-12-24T10:00:00Z,placed,USD,10.00,2026-12-24T10:00:00Z,US",
        "",
        "o-2,c-2,2026-12-24T11:00:00,placed,USD,10.00,2026-12-24T11:00:00Z,US",
        "o-3,c-3,2026-12-24T12:00:00Z,paid,USD,3.50,2026-12-24T12:00:00Z,US,extra",
        '"o-4","c-4","2026-12-24T13:00:00+01:00","paid","GBP","1,000.00","2026-12-24T13:00:00Z",""',
    )
    orders, rejects = parse_csv(data, "raw/day.csv")
    assert [o.order_id for o in orders] == ["o-1"]
    assert [(r.line, r.reasons) for r in rejects] == [
        (4, ("order_ts: timestamp has no time zone: '2026-12-24T11:00:00'",)),
        (5, ("row: too many fields",)),
        (6, ("amount: not a number: '1,000.00'",)),
    ]


def test_parse_csv_handles_bom_crlf_reordered_and_extra_columns():
    header = "\ufeffamount,order_id,customer_id,order_ts,status,currency,updated_at,channel\r\n"
    data = (header + "7.25,o-9,c-9,2026-12-24T09:00:00Z,paid,usd,2026-12-24T09:05:00Z,web\r\n").encode()
    orders, rejects = parse_csv(data, "k")
    assert rejects == []
    assert orders[0].amount == Decimal("7.25") and orders[0].country is None


def test_parse_csv_rejects_whole_file_for_bad_header_or_encoding():
    orders, rejects = parse_csv(b"id,amount\n1,2\n", "raw/x.csv")
    assert orders == [] and rejects[0].line == 0
    assert rejects[0].reasons[0].startswith("file: missing columns order_id, customer_id")
    _, rejects = parse_csv(b"\xff\xfe\x00bad", "raw/y.csv")
    assert rejects[0].reasons == ("file: not UTF-8",)
    _, rejects = parse_csv(b"", "raw/empty.csv")
    assert rejects[0].line == 0


def make(order_id, updated, ts="2026-12-24T10:00:00Z", key="k", line=2, **kw):
    order = validate_row(row(order_id=order_id, order_ts=ts, updated_at=updated, **kw), key, line)
    assert isinstance(order, Order), order
    return order


def test_latest_by_order_keeps_newest_update_and_later_input_on_ties():
    older = make("o-1", "2026-12-24T10:00:00Z", status="placed")
    newer = make("o-1", "2026-12-24T12:00:00Z", status="shipped")
    tie_first = make("o-2", "2026-12-24T10:00:00Z", key="a.csv", status="placed")
    tie_second = make("o-2", "2026-12-24T10:00:00Z", key="b.csv", status="paid")
    result = latest_by_order([newer, older, tie_first, tie_second])
    assert {o.order_id: o.status for o in result} == {"o-1": "shipped", "o-2": "paid"}


def test_by_partition_groups_on_utc_date_in_order():
    late = make("o-2", "2026-12-25T02:00:00Z", ts="2026-12-24T23:30:00-02:00")  # 01:30 UTC on the 25th
    early = make("o-1", "2026-12-24T10:00:00Z")
    also_early = make("o-0", "2026-12-24T10:00:00Z")
    groups = by_partition([late, early, also_early])
    assert list(groups) == [date(2026, 12, 24), date(2026, 12, 25)]
    assert [o.order_id for o in groups[date(2026, 12, 24)]] == ["o-0", "o-1"]


def test_upsert_prefers_newer_and_keeps_lineage_for_unchanged_resends():
    stored = make("o-1", "2026-12-24T10:00:00Z", key="old.csv")
    same = make("o-1", "2026-12-24T10:00:00Z", key="new.csv")
    corrected = make("o-1", "2026-12-24T10:00:00Z", key="fix.csv", amount="20.00")
    older = make("o-1", "2026-12-24T10:00:00Z", ts="2026-12-24T09:00:00Z", key="x.csv")
    newer = make("o-1", "2026-12-24T11:00:00Z", key="late.csv")
    assert upsert([stored], [same])[0].source_key == "old.csv"
    assert upsert([stored], [corrected])[0].amount == Decimal("20.00")
    assert upsert([newer], [stored])[0].source_key == "late.csv"
    assert upsert([stored], [newer, older])[0].source_key == "late.csv"
    assert [o.order_id for o in upsert([stored], [make("o-0", "2026-12-24T10:00:00Z")])] == ["o-0", "o-1"]


def test_quality_summary_counts_and_exact_totals():
    data = (
        "order_id,customer_id,order_ts,status,currency,amount,updated_at\n"
        "o-1,c-1,2026-12-24T10:00:00Z,paid,USD,0.10,2026-12-24T10:00:00Z\n"
        "o-2,c-1,2026-12-24T10:00:00Z,paid,USD,0.20,2026-12-24T10:00:00Z\n"
        "o-3,c-1,2026-12-24T10:00:00Z,placed,eur,9999999999.99,2026-12-24T10:00:00Z\n"
        "o-4,c-1,2026-12-24T10:00:00,refunded,USD,1,2026-12-24T10:00:00Z\n"
        "o-5,c-1,2026-12-24T10:00:00Z,paid,USD,-1,2026-12-24T10:00:00Z\n"
    ).encode()
    orders, rejects = parse_csv(data, "k")
    summary = quality_summary(orders, rejects + [Reject("bad.csv", 0, ("file: not UTF-8",))])
    assert summary == {
        "orders": 3,
        "by_status": {"paid": 2, "placed": 1},
        "by_currency": {"EUR": 1, "USD": 2},
        "amount_by_currency": {"EUR": "9999999999.99", "USD": "0.30"},  # not 0.30000000000000004
        "rejects_by_column": {"amount": 1, "file": 1, "order_ts": 1, "status": 1},
    }
    assert quality_summary([], []) == {
        "orders": 0, "by_status": {}, "by_currency": {}, "amount_by_currency": {}, "rejects_by_column": {},
    }
