"""Metric event model and input validation.

Events arrive as JSON from API Gateway, so validation is explicit and collects
every problem at once: the dashboard (and any producer) gets all field errors
in a single 400 instead of fixing them one round-trip at a time.
"""

from __future__ import annotations

import math
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]{0,62}$")
MAX_DIMENSIONS = 10
MAX_DIMENSION_LENGTH = 128


class ValidationError(Exception):
    """Raised with a mapping of field path -> message."""

    def __init__(self, errors: dict[str, str]):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def parse_timestamp(value: Any) -> datetime:
    """Parse an ISO-8601 string (``Z`` allowed) into an aware UTC datetime.

    Naive timestamps are rejected rather than guessed: a producer in another
    time zone would otherwise land its points hours away from where they belong.
    """
    if not isinstance(value, str) or not value:
        raise ValueError("must be an ISO-8601 timestamp string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("must be an ISO-8601 timestamp string") from exc
    if parsed.tzinfo is None:
        raise ValueError("must include a time zone offset, e.g. 'Z'")
    return parsed.astimezone(timezone.utc)


def format_timestamp(value: datetime) -> str:
    """Fixed-width UTC format so lexical order equals chronological order."""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True)
class MetricEvent:
    name: str
    value: float
    timestamp: datetime
    dimensions: dict[str, str] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    @classmethod
    def from_dict(cls, data: Any, *, now: datetime | None = None, prefix: str = "") -> "MetricEvent":
        errors: dict[str, str] = {}
        if not isinstance(data, dict):
            raise ValidationError({prefix.rstrip(".") or "body": "must be a JSON object"})

        name = data.get("name")
        if not isinstance(name, str) or not NAME_PATTERN.match(name):
            errors[f"{prefix}name"] = (
                "must be 1-63 chars: lowercase letter first, then lowercase letters, digits, '_', '.', '-'"
            )

        value = data.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            errors[f"{prefix}value"] = "must be a finite number"

        timestamp: datetime | None = None
        if data.get("timestamp") is None:
            timestamp = now or datetime.now(timezone.utc)
        else:
            try:
                timestamp = parse_timestamp(data["timestamp"])
            except ValueError as exc:
                errors[f"{prefix}timestamp"] = str(exc)

        dims = data.get("dimensions") or {}
        if not isinstance(dims, dict):
            errors[f"{prefix}dimensions"] = "must be an object of string values"
        elif len(dims) > MAX_DIMENSIONS:
            errors[f"{prefix}dimensions"] = f"at most {MAX_DIMENSIONS} dimensions allowed"
        else:
            for key, dim_value in dims.items():
                if not isinstance(dim_value, str) or not dim_value or len(dim_value) > MAX_DIMENSION_LENGTH:
                    errors[f"{prefix}dimensions.{key}"] = f"must be a non-empty string up to {MAX_DIMENSION_LENGTH} chars"

        if errors:
            raise ValidationError(errors)
        return cls(name=name, value=float(value), timestamp=timestamp, dimensions=dict(dims))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "value": self.value,
            "timestamp": format_timestamp(self.timestamp),
            "dimensions": dict(self.dimensions),
        }
