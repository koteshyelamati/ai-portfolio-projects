import json

import pytest

from metrics_api.http import HttpError, api_handler, error_response, json_body, path_param, query_params

from .events import http_event


def test_json_body_decodes_plain_and_base64():
    assert json_body(http_event("POST /x", body={"a": 1})) == {"a": 1}
    assert json_body(http_event("POST /x", body={"a": 1}, base64_body=True)) == {"a": 1}


@pytest.mark.parametrize("raw", [None, ""])
def test_json_body_requires_a_body(raw):
    with pytest.raises(HttpError) as info:
        json_body(http_event("POST /x", body=raw))
    assert info.value.status == 400


def test_missing_query_and_path_params():
    event = http_event("GET /x")
    assert query_params(event) == {}
    with pytest.raises(HttpError, match="name"):
        path_param(event, "name")


def test_error_response_omits_empty_errors():
    assert json.loads(error_response(404, "nope")["body"]) == {"error": "nope"}


def test_api_handler_maps_http_errors():
    @api_handler
    def handler(event):
        raise HttpError(409, "conflict", {"id": "taken"})

    resp = handler({}, None)
    assert resp["statusCode"] == 409
    assert json.loads(resp["body"]) == {"error": "conflict", "errors": {"id": "taken"}}
