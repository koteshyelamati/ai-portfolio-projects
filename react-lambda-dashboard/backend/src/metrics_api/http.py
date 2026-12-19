"""Helpers for API Gateway HTTP API (payload format 2.0) events."""

from __future__ import annotations

import base64
import json
import logging
from functools import wraps
from typing import Any, Callable

logger = logging.getLogger(__name__)
JSON_HEADERS = {"content-type": "application/json"}


class HttpError(Exception):
    def __init__(self, status: int, message: str, errors: dict[str, str] | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.errors = errors


def response(status: int, body: Any, headers: dict[str, str] | None = None) -> dict[str, Any]:
    return {"statusCode": status, "headers": {**JSON_HEADERS, **(headers or {})}, "body": json.dumps(body)}


def error_response(status: int, message: str, errors: dict[str, str] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"error": message}
    if errors:
        body["errors"] = errors
    return response(status, body)


def json_body(event: dict[str, Any]) -> Any:
    raw = event.get("body")
    if raw is None or raw == "":
        raise HttpError(400, "request body is required")
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HttpError(400, f"body is not valid JSON: {exc.msg}") from exc


def query_params(event: dict[str, Any]) -> dict[str, str]:
    return event.get("queryStringParameters") or {}


def path_param(event: dict[str, Any], name: str) -> str:
    value = (event.get("pathParameters") or {}).get(name)
    if not value:
        raise HttpError(400, f"missing path parameter {name!r}")
    return value


def api_handler(func: Callable[[dict[str, Any]], dict[str, Any]]) -> Callable[[dict[str, Any], Any], dict[str, Any]]:
    """Turn HttpError into a JSON error response; log and hide anything unexpected."""

    @wraps(func)
    def wrapper(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
        try:
            return func(event)
        except HttpError as exc:
            return error_response(exc.status, exc.message, exc.errors)
        except Exception:
            logger.exception("unhandled error for %s", event.get("routeKey"))
            return error_response(500, "internal error")

    return wrapper
