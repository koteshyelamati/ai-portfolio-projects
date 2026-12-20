from datetime import datetime, timedelta, timezone

import pytest

from metrics_api import repository as repo_mod
from metrics_api.models import MetricEvent
from metrics_api.repository import MetricsRepository, RangeTooLargeError

T0 = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)


def ev(name, minutes, value, **dims):
    return MetricEvent(name=name, value=value, timestamp=T0 + timedelta(minutes=minutes), dimensions=dims)


def test_put_and_query_range(table):
    repo = MetricsRepository(table)
    repo.put_events([ev("orders", 0, 1), ev("orders", 30, 2, region="eu"), ev("orders", 90, 3), ev("latency", 10, 50)])

    events = repo.query_events("orders", T0, T0 + timedelta(hours=1))
    assert [e.value for e in events] == [1.0, 2.0]
    assert events[1].dimensions == {"region": "eu"}


def test_query_bounds_are_inclusive(table):
    repo = MetricsRepository(table)
    repo.put_events([ev("m", 0, 1), ev("m", 60, 2)])
    events = repo.query_events("m", T0, T0 + timedelta(minutes=60))
    assert [e.value for e in events] == [1.0, 2.0]


def test_ids_round_trip(table):
    repo = MetricsRepository(table)
    original = ev("m", 0, 1)
    repo.put_events([original])
    (stored,) = repo.query_events("m", T0, T0)
    assert stored.id == original.id
    assert stored.timestamp == original.timestamp


def test_float_values_are_stored_without_binary_noise(table):
    repo = MetricsRepository(table)
    repo.put_events([ev("m", 0, 0.1)])
    (row,) = [i for i in table.scan()["Items"] if i["PK"] == "METRIC#m"]
    assert str(row["value"]) == "0.1"
    (stored,) = repo.query_events("m", T0, T0)
    assert stored.value == 0.1


def test_registry_tracks_latest_timestamp(table):
    repo = MetricsRepository(table)
    repo.put_events([ev("orders", 30, 1), ev("orders", 5, 1), ev("latency", 0, 1)])
    metrics = {m["name"]: m["last_seen"] for m in repo.list_metrics()}
    assert metrics == {"latency": "2026-12-19T10:00:00.000000Z", "orders": "2026-12-19T10:30:00.000000Z"}


def test_retention_sets_ttl(table):
    repo = MetricsRepository(table, retention_days=7)
    repo.put_events([ev("m", 0, 1)])
    rows = {i["PK"]: i for i in table.scan()["Items"]}
    assert int(rows["METRIC#m"]["ttl"]) == int((T0 + timedelta(days=7)).timestamp())
    assert "ttl" not in rows["METRICS"]  # the registry row must outlive expired events


def test_query_paginates(table, monkeypatch):
    repo = MetricsRepository(table)
    repo.put_events([ev("m", i, i) for i in range(30)])
    original_query = table.query
    calls = []

    def small_pages(**kwargs):
        calls.append(kwargs.get("ExclusiveStartKey"))
        return original_query(Limit=7, **kwargs)

    monkeypatch.setattr(table, "query", small_pages)
    events = repo.query_events("m", T0, T0 + timedelta(hours=1))
    assert len(events) == 30
    assert len(calls) >= 5


def test_query_rejects_huge_ranges(table, monkeypatch):
    monkeypatch.setattr(repo_mod, "MAX_EVENTS_PER_QUERY", 3)
    repo = MetricsRepository(table)
    repo.put_events([ev("m", i, i) for i in range(5)])
    with pytest.raises(RangeTooLargeError):
        repo.query_events("m", T0, T0 + timedelta(hours=1))


def test_from_env_reads_table_and_retention(table, monkeypatch):
    monkeypatch.setenv("RETENTION_DAYS", "30")
    repo = MetricsRepository.from_env()
    repo.put_events([ev("m", 0, 1)])
    assert len(repo.query_events("m", T0, T0)) == 1


def _regional(table):
    repo = MetricsRepository(table)
    base = datetime(2026, 12, 20, 9, tzinfo=timezone.utc)
    repo.put_events(
        [
            MetricEvent(name="orders", value=1, timestamp=base, dimensions={"region": "us-east-1", "tier": "free"}),
            MetricEvent(name="orders", value=2, timestamp=base, dimensions={"region": "eu-west-1", "tier": "free"}),
            MetricEvent(name="orders", value=4, timestamp=base, dimensions={"region": "eu-west-1", "tier": "pro"}),
            MetricEvent(name="orders", value=8, timestamp=base),
        ]
    )
    return repo, base


def test_query_filters_by_one_dimension(table):
    repo, base = _regional(table)
    events = repo.query_events("orders", base, base, {"region": "eu-west-1"})
    assert sorted(e.value for e in events) == [2, 4]


def test_query_filters_by_all_dimensions(table):
    repo, base = _regional(table)
    events = repo.query_events("orders", base, base, {"region": "eu-west-1", "tier": "pro"})
    assert [e.value for e in events] == [4]


def test_query_dimension_filter_without_match_is_empty(table):
    repo, base = _regional(table)
    assert repo.query_events("orders", base, base, {"region": "ap-south-1"}) == []


def test_query_empty_filter_returns_everything(table):
    repo, base = _regional(table)
    assert len(repo.query_events("orders", base, base, {})) == 4


def test_dimension_filter_rejects_dotted_keys(table):
    repo, base = _regional(table)
    with pytest.raises(ValueError, match="must not contain"):
        repo.query_events("orders", base, base, {"a.b": "x"})


def test_dimension_values_are_distinct_and_sorted(table):
    repo, base = _regional(table)
    assert repo.dimension_values("orders", base, base) == {
        "region": ["eu-west-1", "us-east-1"],
        "tier": ["free", "pro"],
    }


def test_dimension_values_respect_the_time_range(table):
    repo, base = _regional(table)
    repo.put_events([MetricEvent(name="orders", value=1, timestamp=base + timedelta(days=1), dimensions={"host": "a"})])
    assert "host" not in repo.dimension_values("orders", base, base + timedelta(hours=1))


def test_dimension_values_cap_high_cardinality_keys(table, monkeypatch):
    monkeypatch.setattr(repo_mod, "MAX_VALUES_PER_DIMENSION", 3)
    repo = MetricsRepository(table)
    repo.put_events([ev("orders", i, 1, request_id=f"r{i}") for i in range(10)])
    values = repo.dimension_values("orders", T0, T0 + timedelta(hours=1))
    # One over the cap is kept so the handler can tell the key was truncated.
    assert len(values["request_id"]) == 4
