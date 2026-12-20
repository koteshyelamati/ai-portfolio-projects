"""Minimal HTTP transport (stdlib only) so the client has no requests/urllib3 pin."""

from __future__ import annotations

import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class Response:
    status: int
    body: bytes
    headers: dict[str, str] = field(default_factory=dict)


class Transport(Protocol):
    def __call__(self, method: str, url: str, headers: dict[str, str], body: bytes, timeout: float) -> Response: ...


def urllib_transport(method: str, url: str, headers: dict[str, str], body: bytes, timeout: float) -> Response:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return Response(resp.status, resp.read(), {k.lower(): v for k, v in resp.headers.items()})
    except urllib.error.HTTPError as exc:
        # Non-2xx is a normal outcome for the client to inspect, not an exception here.
        return Response(exc.code, exc.read(), {k.lower(): v for k, v in exc.headers.items()})
