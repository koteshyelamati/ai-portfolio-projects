import json
import threading
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer

import pytest

from devserver.app import make_handler, start_mock_table, to_event
from devserver.seed import demo_events, seed_demo_data
from metrics_api import handlers

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)


def test_to_event_matches_path_templates():
    event, fn = to_event("GET", "/metrics/orders/series?bucket=day&from=2026-12-01T00:00:00Z", None)
    assert fn is handlers.query
    assert event["routeKey"] == "GET /metrics/{name}/series"
    assert event["pathParameters"] == {"name": "orders"}
    assert event["queryStringParameters"] == {"bucket": "day", "from": "2026-12-01T00:00:00Z"}


def test_to_event_joins_repeated_parameters_like_http_api():
    event, _ = to_event("GET", "/metrics/orders/summary?dimension=region:eu-west-1&dimension=tier:pro", None)
    assert event["queryStringParameters"] == {"dimension": "region:eu-west-1,tier:pro"}


def test_to_event_routes_dimensions():
    event, fn = to_event("GET", "/metrics/orders/dimensions", None)
    assert fn is handlers.query
    assert event["routeKey"] == "GET /metrics/{name}/dimensions"


def test_to_event_unknown_route():
    assert to_event("DELETE", "/metrics", None) == (None, None)
    assert to_event("GET", "/events", None) == (None, None)


def test_demo_data_is_deterministic_and_bounded():
    first, second = demo_events(NOW), demo_events(NOW)
    assert [e.to_dict() | {"id": None} for e in first[:20]] == [e.to_dict() | {"id": None} for e in second[:20]]
    assert all(e.timestamp <= NOW for e in first)
    assert {e.name for e in first} == {"orders", "checkout_latency_ms", "payment_errors"}


@pytest.fixture
def server():
    repo, mock = start_mock_table()
    seed_demo_data(repo)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler("http://localhost:5173"))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    handlers.set_repository(None)
    mock.stop()


def test_server_end_to_end(server):
    with urllib.request.urlopen(f"{server}/metrics") as resp:
        assert resp.headers["access-control-allow-origin"] == "http://localhost:5173"
        names = [m["name"] for m in json.load(resp)["metrics"]]
    assert names == ["checkout_latency_ms", "orders", "payment_errors"]

    req = urllib.request.Request(
        f"{server}/events", data=json.dumps({"name": "signups", "value": 1}).encode(), method="POST",
        headers={"content-type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        assert resp.status == 201

    with urllib.request.urlopen(f"{server}/metrics/signups/summary") as resp:
        assert json.load(resp)["count"] == 1


def test_server_returns_api_errors(server):
    with pytest.raises(urllib.error.HTTPError) as info:
        urllib.request.urlopen(f"{server}/metrics/orders/series?bucket=week")
    assert info.value.code == 400
    assert "bucket" in json.load(info.value)["errors"]
