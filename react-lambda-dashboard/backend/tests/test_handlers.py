from datetime import datetime, timedelta, timezone

import pytest

from metrics_api import handlers
from metrics_api.repository import MetricsRepository

from .events import http_event, parse

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def repo(table):
    repository = MetricsRepository(table)
    handlers.set_repository(repository)
    handlers.set_clock(lambda: NOW)
    yield repository
    handlers.set_repository(None)
    handlers.set_clock(lambda: datetime.now(timezone.utc))


def post_events(body, **kwargs):
    return parse(handlers.ingest(http_event("POST /events", body=body, **kwargs), None))


def get(route, name=None, **query):
    return parse(
        handlers.query(http_event(route, path_params={"name": name} if name else None, query=query or None), None)
    )


# --- ingest -----------------------------------------------------------------


def test_ingest_single_event(repo):
    status, body = post_events({"name": "orders", "value": 2, "timestamp": "2026-12-19T11:00:00Z"})
    assert status == 201
    assert body["stored"] == 1
    assert len(repo.query_events("orders", NOW - timedelta(hours=2), NOW)) == 1


def test_ingest_batch(repo):
    status, body = post_events({"events": [{"name": "a", "value": 1}, {"name": "b", "value": 2}]})
    assert status == 201
    assert body["stored"] == 2
    assert len(body["ids"]) == 2


def test_ingest_defaults_timestamp_to_now(repo):
    post_events({"name": "orders", "value": 1})
    (event,) = repo.query_events("orders", NOW, NOW)
    assert event.timestamp == NOW


def test_ingest_base64_body(repo):
    status, _ = post_events({"name": "orders", "value": 1}, base64_body=True)
    assert status == 201


def test_ingest_batch_is_all_or_nothing(repo):
    status, body = post_events({"events": [{"name": "ok", "value": 1}, {"name": "bad", "value": "x"}]})
    assert status == 400
    assert body["errors"] == {"events[1].value": "must be a finite number"}
    assert repo.list_metrics() == []


def test_ingest_single_event_errors_have_no_prefix(repo):
    status, body = post_events({"name": "ok"})
    assert status == 400
    assert set(body["errors"]) == {"value"}


@pytest.mark.parametrize(
    "raw,message",
    [(None, "request body is required"), ("{not json", "body is not valid JSON"), ('{"events": []}', "non-empty")],
)
def test_ingest_rejects_bad_bodies(repo, raw, message):
    resp = handlers.ingest(http_event("POST /events", body=raw), None)
    status, body = parse(resp)
    assert status == 400
    assert message in body["error"]


def test_ingest_limits_batch_size(repo):
    status, _ = post_events({"events": [{"name": "a", "value": 1}] * (handlers.MAX_BATCH + 1)})
    assert status == 413


# --- query ------------------------------------------------------------------


def seed(repo):
    post_events(
        {
            "events": [
                {"name": "orders", "value": 2, "timestamp": "2026-12-19T09:10:00Z"},
                {"name": "orders", "value": 4, "timestamp": "2026-12-19T09:50:00Z"},
                {"name": "orders", "value": 9, "timestamp": "2026-12-19T11:30:00Z"},
                {"name": "orders", "value": 100, "timestamp": "2026-12-17T11:30:00Z"},
                {"name": "latency_ms", "value": 120, "timestamp": "2026-12-19T11:00:00Z"},
            ]
        }
    )


def test_list_metrics_sorted(repo):
    seed(repo)
    status, body = get("GET /metrics")
    assert status == 200
    assert [m["name"] for m in body["metrics"]] == ["latency_ms", "orders"]
    assert body["metrics"][1]["last_seen"] == "2026-12-19T11:30:00.000000Z"


def test_summary_defaults_to_last_24_hours(repo):
    seed(repo)
    status, body = get("GET /metrics/{name}/summary", "orders")
    assert status == 200
    assert body["count"] == 3  # the 2026-12-17 point is outside the window
    assert body["sum"] == 15
    assert body["avg"] == 5
    assert (body["min"], body["max"]) == (2, 9)
    assert body["from"] == "2026-12-18T12:00:00.000000Z"


def test_summary_explicit_range(repo):
    seed(repo)
    _, body = get("GET /metrics/{name}/summary", "orders", **{"from": "2026-12-17T00:00:00Z", "to": "2026-12-18T00:00:00Z"})
    assert body["count"] == 1
    assert body["sum"] == 100


def test_summary_for_unknown_metric_is_empty(repo):
    status, body = get("GET /metrics/{name}/summary", "nothing")
    assert status == 200
    assert body["count"] == 0
    assert body["avg"] is None


def test_series_hourly(repo):
    seed(repo)
    status, body = get("GET /metrics/{name}/series", "orders", **{"from": "2026-12-19T09:00:00Z", "to": "2026-12-19T11:59:59Z"})
    assert status == 200
    assert body["bucket"] == "hour"
    assert [(p["count"], p["sum"]) for p in body["points"]] == [(2, 6), (0, 0), (1, 9)]


@pytest.mark.parametrize(
    "query,field",
    [
        ({"from": "garbage"}, "from"),
        ({"to": "2026-12-19T00:00:00"}, "to"),
        ({"from": "2026-12-19T10:00:00Z", "to": "2026-12-19T09:00:00Z"}, "to"),
        ({"from": "2026-01-01T00:00:00Z"}, "from"),
    ],
)
def test_bad_ranges(repo, query, field):
    status, body = get("GET /metrics/{name}/summary", "orders", **query)
    assert status == 400
    assert field in body["errors"]


def test_series_rejects_unknown_bucket(repo):
    status, body = get("GET /metrics/{name}/series", "orders", bucket="week")
    assert status == 400
    assert "bucket" in body["errors"]


def test_series_rejects_too_many_points(repo):
    status, body = get("GET /metrics/{name}/series", "orders", bucket="minute", **{"from": "2026-12-10T00:00:00Z"})
    assert status == 400
    assert "larger bucket" in body["errors"]["bucket"]


def test_invalid_metric_name(repo):
    status, body = get("GET /metrics/{name}/summary", "Not Valid")
    assert status == 400
    assert "name" in body["errors"]


def test_unknown_route(repo):
    status, _ = get("DELETE /metrics")
    assert status == 404


def test_unexpected_errors_are_hidden(repo, monkeypatch):
    def boom():
        raise RuntimeError("secret detail")

    monkeypatch.setattr(repo, "list_metrics", boom)
    status, body = get("GET /metrics")
    assert status == 500
    assert body == {"error": "internal error"}


def test_responses_are_json(repo):
    resp = handlers.query(http_event("GET /metrics"), None)
    assert resp["headers"]["content-type"] == "application/json"


# --- dimensions ---------------------------------------------------------------


def seed_regions(repo):
    post_events(
        {
            "events": [
                {"name": "orders", "value": 1, "timestamp": "2026-12-19T10:00:00Z", "dimensions": {"region": "us-east-1"}},
                {"name": "orders", "value": 2, "timestamp": "2026-12-19T10:30:00Z", "dimensions": {"region": "eu-west-1"}},
                {
                    "name": "orders",
                    "value": 4,
                    "timestamp": "2026-12-19T11:00:00Z",
                    "dimensions": {"region": "eu-west-1", "tier": "pro"},
                },
            ]
        }
    )


def test_summary_filters_by_dimension(repo):
    seed_regions(repo)
    status, body = get("GET /metrics/{name}/summary", "orders", dimension="region:eu-west-1")
    assert status == 200
    assert (body["count"], body["sum"]) == (2, 6)
    assert body["dimensions"] == {"region": "eu-west-1"}


def test_series_filters_by_several_dimensions(repo):
    seed_regions(repo)
    status, body = get(
        "GET /metrics/{name}/series",
        "orders",
        dimension="region:eu-west-1,tier:pro",
        **{"from": "2026-12-19T10:00:00Z", "to": "2026-12-19T11:59:59Z"},
    )
    assert status == 200
    assert [p["sum"] for p in body["points"]] == [0, 4]


def test_summary_without_filter_has_no_dimensions_field(repo):
    seed_regions(repo)
    _, body = get("GET /metrics/{name}/summary", "orders")
    assert body["count"] == 3
    assert "dimensions" not in body


def test_dimension_values_may_contain_colons(repo):
    post_events({"name": "orders", "value": 1, "dimensions": {"arn": "arn:aws:sqs:eu-west-1:1:q"}})
    _, body = get("GET /metrics/{name}/summary", "orders", dimension="arn:arn:aws:sqs:eu-west-1:1:q")
    assert body["count"] == 1


@pytest.mark.parametrize(
    "raw",
    ["region", "region:", ":eu-west-1", "re.gion:x", "region:a,region:b", ",".join(f"k{i}:v" for i in range(6))],
)
def test_bad_dimension_filters(repo, raw):
    status, body = get("GET /metrics/{name}/summary", "orders", dimension=raw)
    assert status == 400
    assert "dimension" in body["errors"]


def test_repeated_identical_filter_is_fine(repo):
    seed_regions(repo)
    status, body = get("GET /metrics/{name}/summary", "orders", dimension="region:eu-west-1,region:eu-west-1")
    assert (status, body["count"]) == (200, 2)


def test_dimensions_endpoint_lists_values(repo):
    seed_regions(repo)
    status, body = get("GET /metrics/{name}/dimensions", "orders")
    assert status == 200
    assert body["dimensions"] == {"region": ["eu-west-1", "us-east-1"], "tier": ["pro"]}
    assert body["truncated"] == []
    assert body["from"] == "2026-12-18T12:00:00.000000Z"


def test_dimensions_endpoint_reports_truncated_keys(repo, monkeypatch):
    from metrics_api import repository as repo_mod

    monkeypatch.setattr(repo_mod, "MAX_VALUES_PER_DIMENSION", 2)
    monkeypatch.setattr(handlers, "MAX_VALUES_PER_DIMENSION", 2)
    post_events({"events": [{"name": "orders", "value": 1, "dimensions": {"id": f"r{i}"}} for i in range(5)]})
    _, body = get("GET /metrics/{name}/dimensions", "orders")
    assert body["truncated"] == ["id"]
    assert len(body["dimensions"]["id"]) == 2


def test_dimensions_endpoint_validates_range(repo):
    status, body = get("GET /metrics/{name}/dimensions", "orders", **{"from": "nope"})
    assert status == 400
    assert "from" in body["errors"]
