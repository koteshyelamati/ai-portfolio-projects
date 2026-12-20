import re

import pytest
from botocore.credentials import Credentials

from metrics_client.signing import region_from_url, sign_request

from .conftest import ENDPOINT


@pytest.mark.parametrize(
    "url,region",
    [
        (ENDPOINT, "eu-west-1"),
        ("https://x9.execute-api.cn-north-1.amazonaws.com.cn/prod", "cn-north-1"),
        ("https://metrics.example.com/prod", None),
        ("http://127.0.0.1:3001", None),
    ],
)
def test_region_from_url(url, region):
    assert region_from_url(url) == region


def test_sign_request_adds_sigv4_headers(creds):
    headers = sign_request("POST", ENDPOINT + "/events", b"{}", {"content-type": "application/json"}, creds, "eu-west-1")
    auth = headers["Authorization"]
    assert re.match(
        r"^AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/\d{8}/eu-west-1/execute-api/aws4_request, "
        r"SignedHeaders=[a-z0-9;-]*content-type[a-z0-9;-]*, Signature=[0-9a-f]{64}$",
        auth,
    )
    assert re.match(r"^\d{8}T\d{6}Z$", headers["X-Amz-Date"])
    assert headers["X-Amz-Security-Token"] == "session-token"
    assert headers["content-type"] == "application/json"


def test_long_term_credentials_send_no_security_token():
    headers = sign_request("POST", ENDPOINT + "/events", b"{}", {}, Credentials("AKID", "secret"), "eu-west-1")
    assert "X-Amz-Security-Token" not in headers


def test_signature_depends_on_the_body(creds):
    def sig(body):
        return sign_request("POST", ENDPOINT + "/events", body, {}, creds, "eu-west-1")["Authorization"].rsplit("=", 1)[1]

    assert sig(b'{"a":1}') != sig(b'{"a":2}')
