import json

import pytest
from botocore.credentials import Credentials

from metrics_client import MetricsClient, Response

ENDPOINT = "https://abc123.execute-api.eu-west-1.amazonaws.com/prod"


class FakeTransport:
    """Replays scripted responses (or exceptions) and records every request."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, method, url, headers, body, timeout):
        self.requests.append({"method": method, "url": url, "headers": headers, "body": json.loads(body)})
        nxt = self.responses.pop(0) if self.responses else ok()
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def ok(n=None):
    return Response(201, json.dumps({"stored": n or 0, "ids": [f"id{i}" for i in range(n or 0)]}).encode())


def status(code, body=None, headers=None):
    return Response(code, json.dumps(body or {"error": "x"}).encode(), headers or {})


@pytest.fixture
def creds():
    return Credentials("AKIDEXAMPLE", "secret", "session-token")


@pytest.fixture
def make_client(creds):
    def factory(*responses, **kwargs):
        transport = FakeTransport(*responses)
        sleeps = []
        kwargs.setdefault("credentials", creds)
        client = MetricsClient(ENDPOINT, transport=transport, sleep=sleeps.append, jitter=lambda: 1.0, **kwargs)
        return client, transport, sleeps

    return factory
