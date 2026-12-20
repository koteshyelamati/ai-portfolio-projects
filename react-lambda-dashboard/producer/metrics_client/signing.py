"""SigV4 signing for API Gateway ``execute-api`` requests, via botocore."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials

SERVICE = "execute-api"
_EXECUTE_API_HOST = re.compile(r"^[a-z0-9]+\.execute-api\.([a-z0-9-]+)\.amazonaws\.com(\.cn)?$")


def region_from_url(url: str) -> str | None:
    """``https://abc123.execute-api.eu-west-1.amazonaws.com/prod`` -> ``eu-west-1``.

    Custom domains carry no region, so callers fall back to an explicit one.
    """
    match = _EXECUTE_API_HOST.match(urlsplit(url).hostname or "")
    return match.group(1) if match else None


def sign_request(
    method: str, url: str, body: bytes, headers: dict[str, str], credentials: Credentials, region: str
) -> dict[str, str]:
    """Return ``headers`` plus ``Authorization``, ``X-Amz-Date`` and (for temporary
    credentials) ``X-Amz-Security-Token``.

    Signed fresh for every attempt: the signature embeds the request time and
    API Gateway rejects signatures older than five minutes, and refreshable
    credentials may have rotated between retries.
    """
    request = AWSRequest(method=method, url=url, data=body, headers=dict(headers))
    SigV4Auth(credentials.get_frozen_credentials(), SERVICE, region).add_auth(request)
    return dict(request.headers.items())


def resolve_credentials(session: Any | None = None) -> Credentials | None:
    """Credentials from the standard chain (env, profile, SSO, container, instance role)."""
    if session is None:
        import botocore.session

        session = botocore.session.get_session()
    return session.get_credentials()
