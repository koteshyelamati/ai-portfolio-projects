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
from typing import Any, Iterable, Iterator

import boto3
from boto3.dynamodb.conditions import Key

from .models import MetricEvent, format_timestamp, parse_timestamp

REGISTRY_PK = "METRICS"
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

    def query_events(self, name: str, start: datetime, end: datetime) -> list[MetricEvent]:
        condition = Key("PK").eq(f"METRIC#{name}") & Key("SK").between(
            format_timestamp(start), format_timestamp(end) + SK_UPPER_SUFFIX
        )
        events = []
        for item in self._paginate(KeyConditionExpression=condition):
            events.append(self._event_from_item(name, item))
            if len(events) > MAX_EVENTS_PER_QUERY:
                raise RangeTooLargeError(f"more than {MAX_EVENTS_PER_QUERY} events in range; narrow it")
        return events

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
