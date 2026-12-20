"""DynamoDB access layer (single-table design).

Items:
  event:    PK = "METRIC#<name>"  SK = "<utc timestamp>#<id>"   value, dimensions, ttl?
  registry: PK = "METRICS"         SK = "<name>"                  last_seen

The fixed-width timestamp prefix on SK makes a time-range read a single
``Query`` with ``BETWEEN`` instead of a scan.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Iterable, Iterator, Mapping

import boto3
from boto3.dynamodb.conditions import Attr, ConditionBase, Key

from .models import MetricEvent, format_timestamp, parse_timestamp

REGISTRY_PK = "METRICS"
MAX_VALUES_PER_DIMENSION = 100
MAX_EVENTS_PER_QUERY = 50_000
# '~' sorts after every character used in ids, so "<ts>#~" is an inclusive upper bound.
SK_UPPER_SUFFIX = "#~"


def _to_decimal(value: float) -> Decimal:
    # DynamoDB rejects floats; going through str avoids binary-float noise like 0.1000000000000000055.
    return Decimal(str(value))


class MetricsRepository:
    def __init__(self, table: Any, *, retention_days: int | None = None):
        self._table = table
        self._retention_days = retention_days

    @classmethod
    def from_env(cls) -> "MetricsRepository":
        table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
        retention = os.environ.get("RETENTION_DAYS")
        return cls(table, retention_days=int(retention) if retention else None)

    def put_events(self, events: Iterable[MetricEvent]) -> int:
        events = list(events)
        latest: dict[str, datetime] = {}
        with self._table.batch_writer() as batch:
            for event in events:
                batch.put_item(Item=self._event_item(event))
                if event.name not in latest or event.timestamp > latest[event.name]:
                    latest[event.name] = event.timestamp
            for name, seen in latest.items():
                batch.put_item(Item={"PK": REGISTRY_PK, "SK": name, "last_seen": format_timestamp(seen)})
        return len(events)

    def _event_item(self, event: MetricEvent) -> dict[str, Any]:
        item: dict[str, Any] = {
            "PK": f"METRIC#{event.name}",
            "SK": f"{format_timestamp(event.timestamp)}#{event.id}",
            "value": _to_decimal(event.value),
            "dimensions": dict(event.dimensions),
        }
        if self._retention_days:
            item["ttl"] = int((event.timestamp + timedelta(days=self._retention_days)).timestamp())
        return item

    def query_events(
        self, name: str, start: datetime, end: datetime, dimensions: Mapping[str, str] | None = None
    ) -> list[MetricEvent]:
        """Events for ``name`` in [start, end], optionally only those whose dimensions
        contain every ``key: value`` pair in ``dimensions``.

        The filter runs server-side in the ``Query`` (a ``FilterExpression``), so only
        matching items cross the wire. DynamoDB still reads, and bills for, the whole
        key range, which is why the range limits in the handlers stay the same.
        """
        kwargs: dict[str, Any] = {"KeyConditionExpression": self._range_condition(name, start, end)}
        dimension_filter = self._dimension_filter(dimensions or {})
        if dimension_filter is not None:
            kwargs["FilterExpression"] = dimension_filter
        events = []
        for item in self._paginate(**kwargs):
            events.append(self._event_from_item(name, item))
            if len(events) > MAX_EVENTS_PER_QUERY:
                raise RangeTooLargeError(f"more than {MAX_EVENTS_PER_QUERY} events in range; narrow it")
        return events

    def dimension_values(self, name: str, start: datetime, end: datetime) -> dict[str, list[str]]:
        """Distinct dimension values seen for ``name`` in [start, end], sorted.

        Reads only the ``dimensions`` attribute. Each key keeps at most
        ``MAX_VALUES_PER_DIMENSION`` values so a high-cardinality key (a request id
        put in a dimension by mistake) can't blow up the response; those keys are
        reported in ``truncated`` by the handler.
        """
        seen: dict[str, set[str]] = {}
        scanned = 0
        for item in self._paginate(
            KeyConditionExpression=self._range_condition(name, start, end),
            ProjectionExpression="#d",
            ExpressionAttributeNames={"#d": "dimensions"},
        ):
            scanned += 1
            if scanned > MAX_EVENTS_PER_QUERY:
                raise RangeTooLargeError(f"more than {MAX_EVENTS_PER_QUERY} events in range; narrow it")
            for key, value in (item.get("dimensions") or {}).items():
                values = seen.setdefault(key, set())
                if len(values) <= MAX_VALUES_PER_DIMENSION:
                    values.add(value)
        return {key: sorted(values) for key, values in sorted(seen.items())}

    @staticmethod
    def _range_condition(name: str, start: datetime, end: datetime) -> ConditionBase:
        return Key("PK").eq(f"METRIC#{name}") & Key("SK").between(
            format_timestamp(start), format_timestamp(end) + SK_UPPER_SUFFIX
        )

    @staticmethod
    def _dimension_filter(dimensions: Mapping[str, str]) -> ConditionBase | None:
        condition: ConditionBase | None = None
        for key, value in sorted(dimensions.items()):
            if "." in key:
                # boto3 would read "a.b" as a nested path; the API rejects such keys earlier.
                raise ValueError(f"dimension key {key!r} must not contain '.'")
            clause = Attr(f"dimensions.{key}").eq(value)
            condition = clause if condition is None else condition & clause
        return condition

    def list_metrics(self) -> list[dict[str, str]]:
        items = self._paginate(KeyConditionExpression=Key("PK").eq(REGISTRY_PK))
        return [{"name": item["SK"], "last_seen": item["last_seen"]} for item in items]

    def _paginate(self, **kwargs: Any) -> Iterator[dict[str, Any]]:
        while True:
            page = self._table.query(**kwargs)
            yield from page.get("Items", [])
            if "LastEvaluatedKey" not in page:
                return
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    @staticmethod
    def _event_from_item(name: str, item: dict[str, Any]) -> MetricEvent:
        ts, _, event_id = item["SK"].partition("#")
        return MetricEvent(
            name=name,
            value=float(item["value"]),
            timestamp=parse_timestamp(ts),
            dimensions=dict(item.get("dimensions") or {}),
            id=event_id,
        )


class RangeTooLargeError(Exception):
    pass
