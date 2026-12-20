"""Buffered, SigV4-signed producer for ``POST /events``."""

from __future__ import annotations

import json
import logging
import math
import random
import re
import time
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

from .signing import region_from_url, resolve_credentials, sign_request
from .transport import Response, Transport, urllib_transport

logger = logging.getLogger(__name__)

MAX_BATCH = 500  # the API's per-request limit (handlers.MAX_BATCH)
RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]{0,62}$")


class MetricsClientError(Exception):
    """The API rejected a batch, or it still failed after every retry."""

    def __init__(self, message: str, *, status: int | None = None, errors: dict[str, str] | None = None):
        super().__init__(message)
        self.status = status
        self.errors = errors or {}


def _timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class MetricsClient:
    """Record metric events and send them in signed batches.

    >>> with MetricsClient("https://abc.execute-api.eu-west-1.amazonaws.com/prod") as metrics:
    ...     metrics.record("orders", 1, dimensions={"region": "eu-west-1"})

    Events are buffered and sent when ``batch_size`` is reached, on ``flush()``
    and when the ``with`` block exits. Throttling (429), 5xx and connection
    errors are retried with capped exponential backoff and full jitter. A batch
    is stored all-or-nothing by the API, so a retry can't duplicate half of it;
    a 400 is never retried because sending the same payload again can't succeed.
    """

    def __init__(
        self,
        endpoint: str,
        *,
        region: str | None = None,
        credentials: Any | None = None,
        sign: bool = True,
        batch_size: int = MAX_BATCH,
        max_retries: int = 4,
        backoff_base: float = 0.2,
        backoff_cap: float = 5.0,
        timeout: float = 5.0,
        transport: Transport = urllib_transport,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = random.random,
    ):
        if not 1 <= batch_size <= MAX_BATCH:
            raise ValueError(f"batch_size must be between 1 and {MAX_BATCH}")
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        self.url = endpoint.rstrip("/") + "/events"
        self._sign = sign
        self._credentials = credentials
        self._region = region or region_from_url(endpoint)
        if sign and self._region is None:
            raise ValueError("region is required when the endpoint is not an execute-api URL")
        self._batch_size = batch_size
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._backoff_cap = backoff_cap
        self._timeout = timeout
        self._transport = transport
        self._sleep = sleep
        self._jitter = jitter
        self._buffer: list[dict[str, Any]] = []

    # --- public API ---------------------------------------------------------

    def record(
        self,
        name: str,
        value: float,
        *,
        timestamp: datetime | None = None,
        dimensions: Mapping[str, str] | None = None,
    ) -> None:
        """Buffer one event. Obvious mistakes fail here, not in a 400 for the whole batch."""
        if not isinstance(name, str) or not NAME_PATTERN.match(name):
            raise ValueError(f"invalid metric name {name!r}")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"value must be a finite number, got {value!r}")
        event: dict[str, Any] = {"name": name, "value": value}
        ts = _timestamp(timestamp)
        if ts is not None:
            event["timestamp"] = ts
        if dimensions:
            event["dimensions"] = {str(k): str(v) for k, v in dimensions.items()}
        self._buffer.append(event)
        if len(self._buffer) >= self._batch_size:
            self.flush()

    @property
    def pending(self) -> int:
        return len(self._buffer)

    def flush(self) -> list[str]:
        """Send everything buffered; returns the stored event ids.

        On failure the unsent events stay buffered, so the caller can retry later
        (or drop them with ``clear()``).
        """
        ids: list[str] = []
        while self._buffer:
            batch = self._buffer[: self._batch_size]
            ids.extend(self._send(batch))
            del self._buffer[: len(batch)]
        return ids

    def clear(self) -> None:
        self._buffer.clear()

    def __enter__(self) -> "MetricsClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is None:
            self.flush()
        elif self._buffer:
            logger.warning("dropping %d unsent metric events after %s", len(self._buffer), exc_type.__name__)

    # --- internals ----------------------------------------------------------

    def _headers(self, body: bytes) -> dict[str, str]:
        headers = {"content-type": "application/json"}
        if not self._sign:
            return headers
        if self._credentials is None:
            self._credentials = resolve_credentials()
            if self._credentials is None:
                raise MetricsClientError("no AWS credentials found to sign the request")
        return sign_request("POST", self.url, body, headers, self._credentials, self._region)

    def _send(self, batch: list[dict[str, Any]]) -> list[str]:
        body = json.dumps({"events": batch}, separators=(",", ":")).encode()
        attempt = 0
        while True:
            try:
                resp = self._transport("POST", self.url, self._headers(body), body, self._timeout)
            except OSError as exc:  # connection refused/reset, DNS, timeout
                last_error = f"connection error: {exc}"
                resp = None
            if resp is not None:
                if 200 <= resp.status < 300:
                    return list(_json(resp).get("ids", []))
                payload = _json(resp)
                last_error = f"HTTP {resp.status}: {payload.get('error') or payload.get('message') or ''}".strip()
                if resp.status not in RETRYABLE_STATUSES:
                    raise MetricsClientError(last_error, status=resp.status, errors=payload.get("errors"))
            if attempt >= self._max_retries:
                raise MetricsClientError(
                    f"gave up after {attempt + 1} attempts; last error {last_error}",
                    status=resp.status if resp is not None else None,
                )
            delay = self._delay(attempt, resp)
            logger.info("retrying metrics batch in %.2fs (%s)", delay, last_error)
            self._sleep(delay)
            attempt += 1

    def _delay(self, attempt: int, resp: Response | None) -> float:
        retry_after = resp.headers.get("retry-after") if resp is not None else None
        if retry_after:
            try:
                return min(float(retry_after), self._backoff_cap)
            except ValueError:
                pass
        # "Full jitter": spreads retries from many producers instead of synchronising them.
        return self._jitter() * min(self._backoff_cap, self._backoff_base * 2**attempt)


def _json(resp: Response) -> dict[str, Any]:
    try:
        data = json.loads(resp.body or b"{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}
