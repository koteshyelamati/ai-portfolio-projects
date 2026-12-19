"""Builders for API Gateway HTTP API (payload v2) events."""

import base64
import json


def http_event(route_key, *, path_params=None, query=None, body=None, base64_body=False):
    method, path = route_key.split(" ", 1)
    raw_body = None
    if body is not None:
        raw_body = body if isinstance(body, str) else json.dumps(body)
        if base64_body:
            raw_body = base64.b64encode(raw_body.encode()).decode()
    return {
        "version": "2.0",
        "routeKey": route_key,
        "rawPath": path,
        "pathParameters": path_params,
        "queryStringParameters": query,
        "body": raw_body,
        "isBase64Encoded": base64_body,
        "requestContext": {"http": {"method": method, "path": path}},
    }


def parse(resp):
    return resp["statusCode"], json.loads(resp["body"])
