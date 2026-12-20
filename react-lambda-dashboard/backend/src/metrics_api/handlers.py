"""Lambda entry points for the metrics HTTP API.

Two functions so ingestion (write) and dashboard reads get separate IAM
permissions and can scale independently:

  ingest  POST /events
  query   GET  /metrics
          GET  /metrics/{name}/summary?from=&to=
          GET  /metrics/{name}/series?from=&to=&bucket=
          GET  /metrics/{name}/dimensions?from=&to=

summary and series take ``dimension=key:value[,key:value...]`` to keep only events
carrying every listed pair.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .aggregation import BUCKETS, bucketize, summarize
from .http import HttpError, api_handler, json_body, path_param, query_params, response
from .models import NAME_PATTERN, MetricEvent, ValidationError, format_timestamp, parse_timestamp
from .repository import MAX_VALUES_PER_DIMENSION, MetricsRepository, RangeTooLargeError

MAX_BATCH = 500
DEFAULT_RANGE = timedelta(hours=24)
MAX_RANGE = timedelta(days=90)
MAX_DIMENSION_FILTERS = 5
DIMENSION_KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_repository: MetricsRepository | None = None
_clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)  # noqa: E731


def get_repository() -> MetricsRepository:
    # Created lazily and reused across warm invocations.
    global _repository
    if _repository is None:
        _repository = MetricsRepository.from_env()
    return _repository


def set_repository(repo: MetricsRepository | None) -> None:
    global _repository
    _repository = repo


def set_clock(clock: Callable[[], datetime]) -> None:
    global _clock
    _clock = clock


# --- ingest -----------------------------------------------------------------


@api_handler
def ingest(event: dict[str, Any]) -> dict[str, Any]:
    body = json_body(event)
    items = body.get("events") if isinstance(body, dict) and "events" in body else [body]
    if not isinstance(items, list) or not items:
        raise HttpError(400, "'events' must be a non-empty array")
    if len(items) > MAX_BATCH:
        raise HttpError(413, f"at most {MAX_BATCH} events per request")

    now = _clock()
    batch = len(items) > 1 or (isinstance(body, dict) and "events" in body)
    events, errors = [], {}
    for index, item in enumerate(items):
        try:
            events.append(MetricEvent.from_dict(item, now=now, prefix=f"events[{index}]." if batch else ""))
        except ValidationError as exc:
            errors.update(exc.errors)
    if errors:
        # All-or-nothing: a partially stored batch is hard for a producer to retry safely.
        raise HttpError(400, "validation failed", errors)

    stored = get_repository().put_events(events)
    return response(201, {"stored": stored, "ids": [e.id for e in events]})


# --- query ------------------------------------------------------------------


def _metric_name(event: dict[str, Any]) -> str:
    name = path_param(event, "name")
    if not NAME_PATTERN.match(name):
        raise HttpError(400, "invalid metric name", {"name": "must match " + NAME_PATTERN.pattern})
    return name


def _time_range(params: dict[str, str]) -> tuple[datetime, datetime]:
    errors: dict[str, str] = {}
    now = _clock()
    end = start = None
    try:
        end = parse_timestamp(params["to"]) if params.get("to") else now
    except ValueError as exc:
        errors["to"] = str(exc)
    try:
        start = parse_timestamp(params["from"]) if params.get("from") else None
    except ValueError as exc:
        errors["from"] = str(exc)
    if errors:
        raise HttpError(400, "invalid time range", errors)
    if start is None:
        start = end - DEFAULT_RANGE
    if end < start:
        raise HttpError(400, "invalid time range", {"to": "must not be before 'from'"})
    if end - start > MAX_RANGE:
        raise HttpError(400, "invalid time range", {"from": f"range may span at most {MAX_RANGE.days} days"})
    return start, end


def _dimension_filter(params: dict[str, str]) -> dict[str, str]:
    """Parse ``dimension=region:eu-west-1,tier:pro``.

    HTTP API joins repeated query parameters with commas, so
    ``?dimension=a:1&dimension=b:2`` arrives in the same form as ``a:1,b:2``.
    Values are split on the first ':' only, so they may contain colons.
    """
    raw = params.get("dimension")
    if raw is None:
        return {}
    filters: dict[str, str] = {}
    for pair in raw.split(","):
        key, sep, value = pair.partition(":")
        if not sep or not DIMENSION_KEY_PATTERN.match(key) or not value:
            raise HttpError(400, "invalid dimension filter", {"dimension": f"expected key:value pairs, got {pair!r}"})
        if key in filters and filters[key] != value:
            raise HttpError(400, "invalid dimension filter", {"dimension": f"conflicting values for {key!r}"})
        filters[key] = value
    if len(filters) > MAX_DIMENSION_FILTERS:
        raise HttpError(400, "invalid dimension filter", {"dimension": f"at most {MAX_DIMENSION_FILTERS} filters"})
    return filters


def _load(name: str, start: datetime, end: datetime, dimensions: dict[str, str] | None = None) -> list[MetricEvent]:
    try:
        return get_repository().query_events(name, start, end, dimensions or None)
    except RangeTooLargeError as exc:
        raise HttpError(400, str(exc)) from exc


def _range_body(name: str, start: datetime, end: datetime, dimensions: dict[str, str] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"name": name, "from": format_timestamp(start), "to": format_timestamp(end)}
    if dimensions:
        body["dimensions"] = dimensions
    return body


def list_metrics(event: dict[str, Any]) -> dict[str, Any]:
    metrics = sorted(get_repository().list_metrics(), key=lambda m: m["name"])
    return response(200, {"metrics": metrics})


def metric_summary(event: dict[str, Any]) -> dict[str, Any]:
    name = _metric_name(event)
    params = query_params(event)
    start, end = _time_range(params)
    dims = _dimension_filter(params)
    stats = summarize(e.value for e in _load(name, start, end, dims))
    return response(200, {**_range_body(name, start, end, dims), **stats.to_dict()})


def metric_series(event: dict[str, Any]) -> dict[str, Any]:
    name = _metric_name(event)
    params = query_params(event)
    bucket = params.get("bucket", "hour")
    if bucket not in BUCKETS:
        raise HttpError(400, "invalid bucket", {"bucket": f"must be one of {', '.join(BUCKETS)}"})
    start, end = _time_range(params)
    dims = _dimension_filter(params)
    try:
        points = bucketize(_load(name, start, end, dims), start, end, bucket)
    except ValueError as exc:
        raise HttpError(400, "invalid bucket", {"bucket": str(exc)}) from exc
    return response(200, {**_range_body(name, start, end, dims), "bucket": bucket, "points": points})


def metric_dimensions(event: dict[str, Any]) -> dict[str, Any]:
    name = _metric_name(event)
    start, end = _time_range(query_params(event))
    try:
        found = get_repository().dimension_values(name, start, end)
    except RangeTooLargeError as exc:
        raise HttpError(400, str(exc)) from exc
    truncated = sorted(key for key, values in found.items() if len(values) > MAX_VALUES_PER_DIMENSION)
    dimensions = {key: values[:MAX_VALUES_PER_DIMENSION] for key, values in found.items()}
    return response(200, {**_range_body(name, start, end), "dimensions": dimensions, "truncated": truncated})


ROUTES: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "GET /metrics": list_metrics,
    "GET /metrics/{name}/summary": metric_summary,
    "GET /metrics/{name}/series": metric_series,
    "GET /metrics/{name}/dimensions": metric_dimensions,
}


@api_handler
def query(event: dict[str, Any]) -> dict[str, Any]:
    route = ROUTES.get(event.get("routeKey", ""))
    if route is None:
        raise HttpError(404, f"no route for {event.get('routeKey')!r}")
    return route(event)
