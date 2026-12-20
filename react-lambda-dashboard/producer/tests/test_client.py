from datetime import datetime, timedelta, timezone

import pytest

from metrics_client import MAX_BATCH, MetricsClient, MetricsClientError

from .conftest import ENDPOINT, FakeTransport, ok, status


# --- recording and batching -------------------------------------------------


def test_record_and_flush_sends_one_signed_batch(make_client):
    client, transport, _ = make_client(ok(2))
    client.record("orders", 1, dimensions={"region": "eu-west-1"})
    client.record("latency_ms", 182.5, timestamp=datetime(2026, 12, 20, 9, tzinfo=timezone(timedelta(hours=1))))
    assert client.pending == 2

    assert client.flush() == ["id0", "id1"]
    assert client.pending == 0
    (req,) = transport.requests
    assert req["method"] == "POST"
    assert req["url"] == ENDPOINT + "/events"
    assert req["headers"]["Authorization"].startswith("AWS4-HMAC-SHA256 ")
    assert req["body"] == {
        "events": [
            {"name": "orders", "value": 1, "dimensions": {"region": "eu-west-1"}},
            {"name": "latency_ms", "value": 182.5, "timestamp": "2026-12-20T08:00:00Z"},
        ]
    }


def test_flush_with_nothing_buffered_sends_nothing(make_client):
    client, transport, _ = make_client()
    assert client.flush() == []
    assert transport.requests == []


def test_reaching_batch_size_flushes_automatically(make_client):
    client, transport, _ = make_client(batch_size=3)
    for i in range(7):
        client.record("orders", i)
    assert [len(r["body"]["events"]) for r in transport.requests] == [3, 3]
    assert client.pending == 1


def test_context_manager_flushes_on_exit(make_client):
    client, transport, _ = make_client()
    with client as metrics:
        metrics.record("orders", 1)
    assert len(transport.requests) == 1


def test_context_manager_does_not_send_after_an_exception(make_client):
    client, transport, _ = make_client()
    with pytest.raises(RuntimeError):
        with client as metrics:
            metrics.record("orders", 1)
            raise RuntimeError("boom")
    assert transport.requests == []


def test_dimension_values_are_sent_as_strings(make_client):
    client, transport, _ = make_client()
    client.record("orders", 1, dimensions={"shard": 3})
    client.flush()
    assert transport.requests[0]["body"]["events"][0]["dimensions"] == {"shard": "3"}


@pytest.mark.parametrize(
    "kwargs,message",
    [
        ({"name": "Orders", "value": 1}, "invalid metric name"),
        ({"name": "orders", "value": float("nan")}, "finite"),
        ({"name": "orders", "value": True}, "finite"),
        ({"name": "orders", "value": 1, "timestamp": datetime(2026, 12, 20)}, "timezone-aware"),
    ],
)
def test_record_rejects_bad_events_before_buffering(make_client, kwargs, message):
    client, _, _ = make_client()
    with pytest.raises(ValueError, match=message):
        client.record(**kwargs)
    assert client.pending == 0


@pytest.mark.parametrize("kwargs", [{"batch_size": 0}, {"batch_size": MAX_BATCH + 1}, {"max_retries": -1}])
def test_constructor_validates_limits(creds, kwargs):
    with pytest.raises(ValueError):
        MetricsClient(ENDPOINT, credentials=creds, **kwargs)


def test_custom_domain_needs_an_explicit_region(creds):
    with pytest.raises(ValueError, match="region is required"):
        MetricsClient("https://metrics.example.com/prod", credentials=creds)
    MetricsClient("https://metrics.example.com/prod", credentials=creds, region="eu-west-1")


def test_unsigned_mode_for_the_local_dev_server(make_client):
    client, transport, _ = make_client(sign=False, credentials=None)
    client.record("orders", 1)
    client.flush()
    assert "Authorization" not in transport.requests[0]["headers"]


def test_missing_credentials_is_a_clear_error(make_client, monkeypatch):
    monkeypatch.setattr("metrics_client.client.resolve_credentials", lambda: None)
    client, _, _ = make_client(credentials=None)
    client.record("orders", 1)
    with pytest.raises(MetricsClientError, match="no AWS credentials"):
        client.flush()
    assert client.pending == 1


# --- retries ----------------------------------------------------------------


def test_retries_throttling_and_server_errors_with_backoff(make_client):
    client, transport, sleeps = make_client(status(429), status(503), status(500), ok(1))
    client.record("orders", 1)
    assert client.flush() == ["id0"]
    assert len(transport.requests) == 4
    assert sleeps == [0.2, 0.4, 0.8]


def test_every_attempt_is_signed_again(make_client):
    client, transport, _ = make_client(status(503), ok(1))
    client.record("orders", 1)
    client.flush()
    assert all("Authorization" in r["headers"] for r in transport.requests)


def test_backoff_is_capped_and_jittered(creds):
    sleeps = []
    client = MetricsClient(
        ENDPOINT,
        credentials=creds,
        transport=FakeTransport(*[status(503)] * 6, ok()),
        sleep=sleeps.append,
        jitter=lambda: 0.5,
        max_retries=6,
        backoff_base=1.0,
        backoff_cap=4.0,
    )
    client.record("orders", 1)
    client.flush()
    assert sleeps == [0.5, 1.0, 2.0, 2.0, 2.0, 2.0]


def test_retry_after_header_is_honoured_up_to_the_cap(make_client):
    client, _, sleeps = make_client(status(429, headers={"retry-after": "2"}), status(429, headers={"retry-after": "60"}), ok())
    client.record("orders", 1)
    client.flush()
    assert sleeps == [2.0, 5.0]


def test_connection_errors_are_retried(make_client):
    client, transport, _ = make_client(ConnectionResetError("reset"), TimeoutError("slow"), ok(1))
    client.record("orders", 1)
    assert client.flush() == ["id0"]
    assert len(transport.requests) == 3


def test_gives_up_after_max_retries_and_keeps_the_events(make_client):
    client, transport, _ = make_client(*[status(502)] * 3, max_retries=2)
    client.record("orders", 1)
    with pytest.raises(MetricsClientError, match="gave up after 3 attempts") as info:
        client.flush()
    assert info.value.status == 502
    assert len(transport.requests) == 3
    assert client.pending == 1  # still buffered for a later flush


def test_validation_errors_are_not_retried(make_client):
    errors = {"events[0].value": "must be a finite number"}
    client, transport, sleeps = make_client(status(400, {"error": "validation failed", "errors": errors}))
    client.record("orders", 1)
    with pytest.raises(MetricsClientError) as info:
        client.flush()
    assert info.value.status == 400
    assert info.value.errors == errors
    assert len(transport.requests) == 1
    assert sleeps == []


def test_forbidden_is_not_retried(make_client):
    client, transport, _ = make_client(status(403, {"message": "Forbidden"}))
    client.record("orders", 1)
    with pytest.raises(MetricsClientError, match="HTTP 403: Forbidden"):
        client.flush()
    assert len(transport.requests) == 1


def test_a_failed_batch_does_not_drop_earlier_successes(make_client):
    client, transport, _ = make_client(ok(2), status(400), batch_size=2)
    client.record("orders", 1)
    client.record("orders", 2)  # auto-flush, succeeds
    client.record("orders", 3)
    with pytest.raises(MetricsClientError):
        client.flush()
    assert client.pending == 1
    assert len(transport.requests) == 2
