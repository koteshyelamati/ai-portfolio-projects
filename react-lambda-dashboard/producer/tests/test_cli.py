import json

from metrics_client import MetricsClient
from metrics_client.__main__ import main

from .conftest import ENDPOINT, FakeTransport, ok, status


def factory(transport, creds):
    def make(endpoint, **kwargs):
        return MetricsClient(endpoint, transport=transport, credentials=creds, sleep=lambda _: None, **kwargs)

    return make


def test_cli_sends_one_event(capsys, creds):
    transport = FakeTransport(ok(1))
    code = main(["--endpoint", ENDPOINT, "orders", "3", "--dim", "region=eu-west-1"], client_factory=factory(transport, creds))
    assert code == 0
    assert json.loads(capsys.readouterr().out) == {"stored": 1, "ids": ["id0"]}
    assert transport.requests[0]["body"]["events"] == [{"name": "orders", "value": 3.0, "dimensions": {"region": "eu-west-1"}}]


def test_cli_reads_endpoint_from_env(monkeypatch, creds):
    monkeypatch.setenv("METRICS_API_URL", ENDPOINT)
    transport = FakeTransport(ok(1))
    assert main(["orders", "1"], client_factory=factory(transport, creds)) == 0
    assert transport.requests[0]["url"] == ENDPOINT + "/events"


def test_cli_requires_an_endpoint(monkeypatch, capsys):
    monkeypatch.delenv("METRICS_API_URL", raising=False)
    assert main(["orders", "1"]) == 2
    assert "METRICS_API_URL" in capsys.readouterr().err


def test_cli_reports_api_errors(capsys, creds):
    transport = FakeTransport(status(400, {"error": "validation failed", "errors": {"value": "bad"}}))
    assert main(["--endpoint", ENDPOINT, "orders", "1"], client_factory=factory(transport, creds)) == 1
    err = capsys.readouterr().err
    assert "HTTP 400" in err and '"value": "bad"' in err


def test_cli_no_sign(creds):
    transport = FakeTransport(ok(1))
    main(["--endpoint", "http://127.0.0.1:3001", "--no-sign", "orders", "1"], client_factory=factory(transport, creds))
    assert "Authorization" not in transport.requests[0]["headers"]
