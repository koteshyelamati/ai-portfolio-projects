"""Deterministic demo data: daily/hourly patterns so the dashboard has shape."""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

from metrics_api.models import MetricEvent
from metrics_api.repository import MetricsRepository


def demo_events(now: datetime, days: int = 7, seed: int = 42) -> list[MetricEvent]:
    rng = random.Random(seed)
    start = (now - timedelta(days=days)).replace(minute=0, second=0, microsecond=0)
    events: list[MetricEvent] = []
    t = start
    while t <= now:
        daily = 0.5 + 0.5 * math.sin((t.hour - 8) / 24 * 2 * math.pi)  # peaks mid-afternoon UTC
        for region in ("us-east-1", "eu-west-1"):
            for _ in range(rng.randint(1, 3) + int(4 * daily)):
                ts = t + timedelta(minutes=rng.randint(0, 59))
                if ts > now:
                    continue
                events.append(MetricEvent(name="orders", value=1, timestamp=ts, dimensions={"region": region}))
                events.append(
                    MetricEvent(
                        name="checkout_latency_ms",
                        value=round(rng.gauss(180 + 120 * daily, 30), 1),
                        timestamp=ts,
                        dimensions={"region": region},
                    )
                )
        if rng.random() < 0.15:
            events.append(MetricEvent(name="payment_errors", value=rng.randint(1, 4), timestamp=t))
        t += timedelta(hours=1)
    return events


def seed_demo_data(repo: MetricsRepository, now: datetime | None = None) -> int:
    return repo.put_events(demo_events(now or datetime.now(timezone.utc)))
