"""Pure-Python order transforms: parse, validate, de-duplicate, partition.

Nothing here touches S3, so the rules can be tested quickly and reused by the
local runner and the Glue job alike.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Iterable

REQUIRED_COLUMNS = ("order_id", "customer_id", "order_ts", "status", "currency", "amount", "updated_at")
OPTIONAL_COLUMNS = ("country",)
STATUSES = frozenset({"placed", "paid", "shipped", "delivered", "cancelled", "returned"})
MAX_AMOUNT = Decimal("9999999999.99")  # fits decimal(12, 2)
CENT = Decimal("0.01")

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_CURRENCY = re.compile(r"[A-Z]{3}")
_COUNTRY = re.compile(r"[A-Z]{2}")


@dataclass(frozen=True)
class Order:
    order_id: str
    customer_id: str
    order_ts: datetime  # UTC
    status: str
    currency: str
    amount: Decimal  # two decimal places
    updated_at: datetime  # UTC
    country: str | None
    source_key: str
    source_line: int
    run_id: str = ""  # the job run that first wrote this version; set when written

    @property
    def order_date(self) -> date:
        return self.order_ts.date()


@dataclass(frozen=True)
class Reject:
    source_key: str
    line: int  # 1-based line in the file; 0 for a whole-file problem
    reasons: tuple[str, ...]
    raw: dict[str, str] = field(default_factory=dict)

    def to_json(self) -> dict:
        return {"source_key": self.source_key, "line": self.line, "reasons": list(self.reasons), "raw": self.raw}


class SchemaError(ValueError):
    """The file can't be read as orders at all (bad header, not UTF-8)."""


def parse_timestamp(value: str) -> datetime:
    """ISO 8601 with an explicit offset (``Z`` or ``+hh:mm``), returned in UTC.

    Naive timestamps are rejected: guessing a time zone would put orders in the
    wrong daily partition.
    """
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"not an ISO 8601 timestamp: {value!r}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"timestamp has no time zone: {value!r}")
    return parsed.astimezone(timezone.utc)


def parse_amount(value: str) -> Decimal:
    text = value.strip()
    try:
        amount = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"not a number: {value!r}") from exc
    if not amount.is_finite():
        raise ValueError(f"not a number: {value!r}")
    if amount < 0:
        raise ValueError("amount is negative")
    if amount != amount.quantize(CENT):
        raise ValueError(f"amount has more than 2 decimal places: {value!r}")
    if amount > MAX_AMOUNT:
        raise ValueError("amount is too large")
    return amount.quantize(CENT)


def validate_row(row: dict[str, str], source_key: str, line: int) -> Order | Reject:
    """Turn one CSV row into an Order, or a Reject listing every problem found."""
    values = {k: (row.get(k) or "").strip() for k in REQUIRED_COLUMNS + OPTIONAL_COLUMNS}
    reasons: list[str] = []
    for column in REQUIRED_COLUMNS:
        if not values[column]:
            reasons.append(f"{column}: missing")

    def check(column: str, parse):
        if not values[column]:
            return None
        try:
            return parse(values[column])
        except ValueError as exc:
            reasons.append(f"{column}: {exc}")
            return None

    for column in ("order_id", "customer_id"):
        if values[column] and not _ID.fullmatch(values[column]):
            reasons.append(f"{column}: invalid id {values[column]!r}")
    order_ts = check("order_ts", parse_timestamp)
    updated_at = check("updated_at", parse_timestamp)
    amount = check("amount", parse_amount)
    status = values["status"].lower()
    if status and status not in STATUSES:
        reasons.append(f"status: unknown {values['status']!r}")
    currency = values["currency"].upper()
    if currency and not _CURRENCY.fullmatch(currency):
        reasons.append(f"currency: not a 3-letter code {values['currency']!r}")
    country = values["country"].upper() or None
    if country and not _COUNTRY.fullmatch(country):
        reasons.append(f"country: not a 2-letter code {values['country']!r}")
    if order_ts and updated_at and updated_at < order_ts:
        reasons.append("updated_at: before order_ts")

    if reasons:
        raw = {k: v for k, v in row.items() if k is not None}
        return Reject(source_key, line, tuple(reasons), raw)
    return Order(
        order_id=values["order_id"],
        customer_id=values["customer_id"],
        order_ts=order_ts,
        status=status,
        currency=currency,
        amount=amount,
        updated_at=updated_at,
        country=country,
        source_key=source_key,
        source_line=line,
    )


def parse_csv(data: bytes, source_key: str) -> tuple[list[Order], list[Reject]]:
    """Parse one raw file. A bad header rejects the whole file (one Reject, line 0)."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], [Reject(source_key, 0, ("file: not UTF-8",))]
    reader = csv.DictReader(io.StringIO(text, newline=""))
    header = [h.strip() for h in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED_COLUMNS if c not in header]
    if missing:
        return [], [Reject(source_key, 0, (f"file: missing columns {', '.join(missing)}",))]
    reader.fieldnames = header
    orders: list[Order] = []
    rejects: list[Reject] = []
    for row in reader:
        line = reader.line_num
        if None in row:  # more cells than header columns
            rejects.append(Reject(source_key, line, ("row: too many fields",), {k: v for k, v in row.items() if k}))
            continue
        if all(not (v or "").strip() for v in row.values()):
            continue  # blank line
        result = validate_row(row, source_key, line)
        (orders if isinstance(result, Order) else rejects).append(result)
    return orders, rejects


def latest_by_order(orders: Iterable[Order]) -> list[Order]:
    """One row per order_id: the latest ``updated_at`` wins; on a tie, the later input wins.

    Input order is (source key, line), so feeding files in key order makes the
    result deterministic, and rerunning the same files gives the same output.
    """
    best: dict[str, Order] = {}
    for order in orders:
        current = best.get(order.order_id)
        if current is None or order.updated_at >= current.updated_at:
            best[order.order_id] = order
    return sorted(best.values(), key=lambda o: (o.order_ts, o.order_id))


def by_partition(orders: Iterable[Order]) -> dict[date, list[Order]]:
    """Group orders by ``order_date`` (UTC), each group sorted by time then id."""
    groups: dict[date, list[Order]] = {}
    for order in orders:
        groups.setdefault(order.order_date, []).append(order)
    return {d: sorted(rows, key=lambda o: (o.order_ts, o.order_id)) for d, rows in sorted(groups.items())}



def _business_fields(order: Order) -> tuple:
    return (order.customer_id, order.order_ts, order.status, order.currency, order.amount, order.country)


def upsert(existing: Iterable[Order], incoming: Iterable[Order]) -> list[Order]:
    """Merge a new batch into stored rows, one row per order_id.

    A newer ``updated_at`` wins. On a tie the incoming row wins only if it
    differs, so re-sending an unchanged row keeps the original's lineage
    (source file and run id) and a rerun leaves the data exactly as it was.
    """
    merged = {o.order_id: o for o in latest_by_order(existing)}
    for order in latest_by_order(incoming):
        current = merged.get(order.order_id)
        if current is None or order.updated_at > current.updated_at:
            merged[order.order_id] = order
        elif order.updated_at == current.updated_at and _business_fields(order) != _business_fields(current):
            merged[order.order_id] = order
    return sorted(merged.values(), key=lambda o: (o.order_ts, o.order_id))


def quality_summary(accepted: Iterable[Order], rejects: Iterable[Reject]) -> dict:
    """Counts for the run manifest, so a run can be checked without reading Parquet.

    ``accepted`` is the latest version of each order this run accepted. Amount totals
    are per currency (adding EUR to USD means nothing) and kept as exact decimal
    strings. Each reject counts once per column it failed on.
    """
    statuses: dict[str, int] = {}
    currencies: dict[str, int] = {}
    totals: dict[str, Decimal] = {}
    rows = 0
    for order in accepted:
        rows += 1
        statuses[order.status] = statuses.get(order.status, 0) + 1
        currencies[order.currency] = currencies.get(order.currency, 0) + 1
        totals[order.currency] = totals.get(order.currency, Decimal("0.00")) + order.amount
    reasons: dict[str, int] = {}
    for reject in rejects:
        for column in sorted({r.split(":", 1)[0] for r in reject.reasons}):
            reasons[column] = reasons.get(column, 0) + 1
    return {
        "orders": rows,
        "by_status": dict(sorted(statuses.items())),
        "by_currency": dict(sorted(currencies.items())),
        "amount_by_currency": {c: str(totals[c]) for c in sorted(totals)},
        "rejects_by_column": dict(sorted(reasons.items())),
    }
