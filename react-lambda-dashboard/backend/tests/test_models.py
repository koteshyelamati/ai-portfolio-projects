from datetime import datetime, timezone

import pytest

from metrics_api.models import MetricEvent, ValidationError, format_timestamp, parse_timestamp

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)


def test_parses_valid_event():
    event = MetricEvent.from_dict(
        {"name": "orders.count", "value": 3, "timestamp": "2026-12-19T10:00:00Z", "dimensions": {"region": "eu"}}
    )
    assert event.name == "orders.count"
    assert event.value == 3.0
    assert event.timestamp == datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
    assert event.dimensions == {"region": "eu"}
    assert len(event.id) == 32


def test_missing_timestamp_defaults_to_now():
    event = MetricEvent.from_dict({"name": "latency_ms", "value": 1.5}, now=NOW)
    assert event.timestamp == NOW


def test_offsets_are_normalised_to_utc():
    assert parse_timestamp("2026-12-19T12:00:00+05:30") == datetime(2026, 12, 19, 6, 30, tzinfo=timezone.utc)


@pytest.mark.parametrize("value", ["2026-12-19T12:00:00", "yesterday", "", 123])
def test_rejects_bad_timestamps(value):
    with pytest.raises(ValueError):
        parse_timestamp(value)


def test_collects_all_field_errors():
    with pytest.raises(ValidationError) as info:
        MetricEvent.from_dict({"name": "Bad Name", "value": "7", "timestamp": "nope", "dimensions": {"a": 1}})
    assert set(info.value.errors) == {"name", "value", "timestamp", "dimensions.a"}


@pytest.mark.parametrize("value", [True, float("nan"), float("inf"), None])
def test_rejects_non_finite_or_boolean_values(value):
    with pytest.raises(ValidationError) as info:
        MetricEvent.from_dict({"name": "x", "value": value})
    assert "value" in info.value.errors


def test_error_paths_use_prefix_for_batches():
    with pytest.raises(ValidationError) as info:
        MetricEvent.from_dict({"name": "x"}, prefix="events[2].")
    assert "events[2].value" in info.value.errors


def test_rejects_non_object():
    with pytest.raises(ValidationError) as info:
        MetricEvent.from_dict(["x"])
    assert info.value.errors == {"body": "must be a JSON object"}


def test_too_many_dimensions():
    dims = {f"k{i}": "v" for i in range(11)}
    with pytest.raises(ValidationError) as info:
        MetricEvent.from_dict({"name": "x", "value": 1, "dimensions": dims})
    assert "dimensions" in info.value.errors


def test_formatted_timestamps_sort_chronologically():
    early = format_timestamp(datetime(2026, 1, 2, 3, 4, 5, 6, tzinfo=timezone.utc))
    late = format_timestamp(datetime(2026, 1, 2, 3, 4, 5, 60, tzinfo=timezone.utc))
    assert early == "2026-01-02T03:04:05.000006Z"
    assert early < late


def test_round_trip_dict():
    event = MetricEvent.from_dict({"name": "x", "value": 2, "timestamp": "2026-12-19T10:00:00Z"})
    assert MetricEvent.from_dict(event.to_dict()).timestamp == event.timestamp
