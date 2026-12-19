"""Pure aggregation helpers: summary statistics and time bucketing.

Kept free of AWS so the maths is unit-tested without mocks.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable

from .models import MetricEvent, format_timestamp

BUCKETS: dict[str, timedelta] = {
    "minute": timedelta(minutes=1),
    "hour": timedelta(hours=1),
    "day": timedelta(days=1),
}
MAX_POINTS = 2000


@dataclass(frozen=True)
class Summary:
    count: int
    sum: float
    avg: float | None
    min: float | None
    max: float | None

    def to_dict(self) -> dict:
        return {"count": self.count, "sum": self.sum, "avg": self.avg, "min": self.min, "max": self.max}


def summarize(values: Iterable[float]) -> Summary:
    values = list(values)
    if not values:
        return Summary(count=0, sum=0.0, avg=None, min=None, max=None)
    total = sum(values)
    return Summary(count=len(values), sum=total, avg=total / len(values), min=min(values), max=max(values))


def floor_to_bucket(ts: datetime, bucket: str) -> datetime:
    ts = ts.astimezone(timezone.utc)
    if bucket == "minute":
        return ts.replace(second=0, microsecond=0)
    if bucket == "hour":
        return ts.replace(minute=0, second=0, microsecond=0)
    if bucket == "day":
        return ts.replace(hour=0, minute=0, second=0, microsecond=0)
    raise ValueError(f"unknown bucket {bucket!r}; expected one of {sorted(BUCKETS)}")


def bucket_count(start: datetime, end: datetime, bucket: str) -> int:
    first = floor_to_bucket(start, bucket)
    return int((end - first) / BUCKETS[bucket]) + 1


def bucketize(events: Iterable[MetricEvent], start: datetime, end: datetime, bucket: str) -> list[dict]:
    """Group events into contiguous buckets covering [start, end].

    Empty buckets are included (count 0, stats None) so a chart shows gaps
    as gaps instead of drawing a straight line across missing data.
    """
    if end < start:
        raise ValueError("end must not be before start")
    if bucket not in BUCKETS:
        raise ValueError(f"unknown bucket {bucket!r}; expected one of {sorted(BUCKETS)}")
    if bucket_count(start, end, bucket) > MAX_POINTS:
        raise ValueError(f"range produces more than {MAX_POINTS} {bucket} buckets; use a larger bucket")

    grouped: dict[datetime, list[float]] = {}
    for event in events:
        if start <= event.timestamp <= end:
            grouped.setdefault(floor_to_bucket(event.timestamp, bucket), []).append(event.value)

    step = BUCKETS[bucket]
    points = []
    cursor = floor_to_bucket(start, bucket)
    while cursor <= end:
        stats = summarize(grouped.get(cursor, []))
        points.append({"start": format_timestamp(cursor), **stats.to_dict()})
        cursor += step
    return points
