from datetime import datetime, timedelta, timezone

import pytest

from metrics_api.aggregation import MAX_POINTS, bucketize, floor_to_bucket, summarize
from metrics_api.models import MetricEvent

T0 = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)


def ev(minutes: float, value: float) -> MetricEvent:
    return MetricEvent(name="m", value=value, timestamp=T0 + timedelta(minutes=minutes))


def test_summarize_values():
    s = summarize([1, 2, 3, 6])
    assert (s.count, s.sum, s.avg, s.min, s.max) == (4, 12, 3, 1, 6)


def test_summarize_empty():
    assert summarize([]).to_dict() == {"count": 0, "sum": 0.0, "avg": None, "min": None, "max": None}


@pytest.mark.parametrize(
    "bucket,expected",
    [
        ("minute", datetime(2026, 12, 19, 10, 37, tzinfo=timezone.utc)),
        ("hour", datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)),
        ("day", datetime(2026, 12, 19, tzinfo=timezone.utc)),
    ],
)
def test_floor_to_bucket(bucket, expected):
    assert floor_to_bucket(T0 + timedelta(minutes=37, seconds=12), bucket) == expected


def test_bucketize_fills_gaps():
    events = [ev(5, 1), ev(10, 3), ev(130, 10)]
    points = bucketize(events, T0, T0 + timedelta(hours=2, minutes=30), "hour")
    assert [p["start"] for p in points] == [
        "2026-12-19T10:00:00.000000Z",
        "2026-12-19T11:00:00.000000Z",
        "2026-12-19T12:00:00.000000Z",
    ]
    assert [p["count"] for p in points] == [2, 0, 1]
    assert points[0]["avg"] == 2
    assert points[1]["avg"] is None


def test_bucketize_ignores_events_outside_range():
    points = bucketize([ev(-1, 100), ev(1, 1), ev(61, 100)], T0, T0 + timedelta(minutes=59), "hour")
    assert len(points) == 1
    assert points[0]["sum"] == 1


def test_bucketize_rejects_unknown_bucket():
    with pytest.raises(ValueError, match="unknown bucket"):
        bucketize([], T0, T0, "week")


def test_bucketize_rejects_reversed_range():
    with pytest.raises(ValueError, match="end must not be before start"):
        bucketize([], T0, T0 - timedelta(hours=1), "hour")


def test_bucketize_caps_point_count():
    with pytest.raises(ValueError, match=str(MAX_POINTS)):
        bucketize([], T0, T0 + timedelta(days=30), "minute")
