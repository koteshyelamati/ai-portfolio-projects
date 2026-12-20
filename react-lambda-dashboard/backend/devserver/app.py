from __future__ import annotations

import json
import os
import re
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qsl, urlsplit

import boto3
from moto import mock_aws

from metrics_api import handlers
from metrics_api.repository import MetricsRepository

TABLE_NAME = "metrics-local"

# Same route keys as template.yaml; path templates become regexes.
ROUTES = [
    ("POST", "/events", "POST /events", handlers.ingest),
    *[(key.split(" ")[0], key.split(" ")[1], key, handlers.query) for key in handlers.ROUTES],
]


def _compile(path: str) -> re.Pattern[str]:
    return re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", path) + "$")


COMPILED = [(method, _compile(path), key, fn) for method, path, key, fn in ROUTES]


def start_mock_table():
    """Start moto and create the table. Returns (repository, mock); call mock.stop() when done."""
    os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
    os.environ.setdefault("AWS_ACCESS_KEY_ID", "local")
    os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "local")
    mock = mock_aws()
    mock.start()
    table = boto3.resource("dynamodb").create_table(
        TableName=TABLE_NAME,
        KeySchema=[{"AttributeName": "PK", "KeyType": "HASH"}, {"AttributeName": "SK", "KeyType": "RANGE"}],
        AttributeDefinitions=[
            {"AttributeName": "PK", "AttributeType": "S"},
            {"AttributeName": "SK", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    repo = MetricsRepository(table)
    handlers.set_repository(repo)
    return repo, mock


def _query_parameters(raw: str) -> dict[str, str]:
    # Like API Gateway HTTP API: repeated parameters are joined with commas.
    joined: dict[str, str] = {}
    for key, value in parse_qsl(raw):
        joined[key] = f"{joined[key]},{value}" if key in joined else value
    return joined


def to_event(method: str, raw_path: str, body: bytes | None):
    url = urlsplit(raw_path)
    for route_method, pattern, key, fn in COMPILED:
        match = pattern.match(url.path)
        if match and route_method == method:
            query = _query_parameters(url.query)
            event = {
                "version": "2.0",
                "routeKey": key,
                "rawPath": url.path,
                "rawQueryString": url.query,
                "pathParameters": match.groupdict() or None,
                "queryStringParameters": query or None,
                "body": body.decode("utf-8") if body else None,
                "isBase64Encoded": False,
                "requestContext": {"http": {"method": method, "path": url.path}},
            }
            return event, fn
    return None, None


def make_handler(allowed_origin: str):
    class Handler(BaseHTTPRequestHandler):
        def _cors(self):
            # Mirrors the HttpApi CorsConfiguration in template.yaml.
            self.send_header("access-control-allow-origin", allowed_origin)
            self.send_header("access-control-allow-headers", "content-type")
            self.send_header("access-control-allow-methods", "GET, OPTIONS")
            self.send_header("vary", "origin")

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.end_headers()

        def _dispatch(self, method: str):
            length = int(self.headers.get("content-length") or 0)
            body = self.rfile.read(length) if length else None
            event, fn = to_event(method, self.path, body)
            if fn is None:
                result = {"statusCode": 404, "headers": {"content-type": "application/json"},
                          "body": json.dumps({"error": "not found"})}
            else:
                result = fn(event, None)
            payload = result["body"].encode()
            self.send_response(result["statusCode"])
            for name, value in result.get("headers", {}).items():
                self.send_header(name, value)
            self._cors()
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def log_message(self, fmt, *args):  # quieter than the default stderr format
            print(f"{self.command} {self.path} -> {args[1] if len(args) > 1 else ''}")

    return Handler
