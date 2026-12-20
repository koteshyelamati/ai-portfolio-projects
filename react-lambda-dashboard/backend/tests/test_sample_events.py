"""The JSON files in events/ are for `sam local invoke`; make sure they still work."""

import json
from pathlib import Path

import pytest

from metrics_api import handlers
from metrics_api.repository import MetricsRepository

EVENTS = Path(__file__).resolve().parents[1] / "events"


def load(name):
    return json.loads((EVENTS / name).read_text())


@pytest.fixture
def repo(table):
    repository = MetricsRepository(table)
    handlers.set_repository(repository)
    yield repository
    handlers.set_repository(None)


def test_sample_events_drive_both_functions(repo):
    assert handlers.ingest(load("post-events.json"), None)["statusCode"] == 201

    listed = json.loads(handlers.query(load("list-metrics.json"), None)["body"])
    assert [m["name"] for m in listed["metrics"]] == ["latency_ms", "orders"]

    series = handlers.query(load("series.json"), None)
    body = json.loads(series["body"])
    assert series["statusCode"] == 200
    assert sum(p["count"] for p in body["points"]) == 1


def test_dimension_sample_events(repo):
    handlers.ingest(load("post-events.json"), None)

    dims = json.loads(handlers.query(load("dimensions.json"), None)["body"])
    assert dims["dimensions"] == {"region": ["eu-west-1"]}

    series = json.loads(handlers.query(load("series-by-region.json"), None)["body"])
    assert series["dimensions"] == {"region": "eu-west-1"}
    assert sum(p["sum"] for p in series["points"]) == 3


def test_every_sample_event_has_a_known_route():
    for path in EVENTS.glob("*.json"):
        route = json.loads(path.read_text())["routeKey"]
        assert route == "POST /events" or route in handlers.ROUTES, path.name
