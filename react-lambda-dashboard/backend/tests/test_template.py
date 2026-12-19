"""Checks on template.yaml that tie the infrastructure to the code: handler paths,
routes, table keys and IAM scope. cfn-lint covers schema validity separately."""

import importlib
from pathlib import Path

import pytest
from cfnlint.decode import decode

from metrics_api import handlers

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def template():
    tpl, errors = decode(str(BACKEND / "template.yaml"))
    assert not errors, errors
    return tpl


@pytest.fixture(scope="module")
def resources(template):
    return template["Resources"]


def functions(resources):
    return {k: v["Properties"] for k, v in resources.items() if v["Type"] == "AWS::Serverless::Function"}


def http_routes(fn_props):
    return {
        f"{e['Properties']['Method']} {e['Properties']['Path']}": e["Properties"]
        for e in fn_props.get("Events", {}).values()
        if e["Type"] == "HttpApi"
    }


def test_code_uri_contains_the_package(template):
    code_uri = template["Globals"]["Function"]["CodeUri"]
    assert (BACKEND / code_uri / "metrics_api" / "handlers.py").is_file()
    assert not (BACKEND / code_uri / "tests").exists()


def test_handlers_resolve_to_callables(resources):
    for name, props in functions(resources).items():
        module, _, attr = props["Handler"].rpartition(".")
        assert callable(getattr(importlib.import_module(module), attr)), name


def test_query_routes_match_the_router(resources):
    routes = http_routes(functions(resources)["QueryFunction"])
    assert set(routes) == set(handlers.ROUTES)


def test_ingest_route_requires_iam_auth(resources):
    routes = http_routes(functions(resources)["IngestFunction"])
    assert set(routes) == {"POST /events"}
    assert routes["POST /events"]["Auth"]["Authorizer"] == "AWS_IAM"


def test_read_routes_are_unauthenticated_gets(resources):
    for key, props in http_routes(functions(resources)["QueryFunction"]).items():
        assert key.startswith("GET ")
        assert "Auth" not in props


def test_least_privilege_policies(resources):
    fns = functions(resources)
    assert [list(p) for p in fns["IngestFunction"]["Policies"]] == [["DynamoDBWritePolicy"]]
    assert [list(p) for p in fns["QueryFunction"]["Policies"]] == [["DynamoDBReadPolicy"]]


def test_table_keys_match_repository(resources):
    table = resources["MetricsTable"]
    props = table["Properties"]
    assert {k["AttributeName"]: k["KeyType"] for k in props["KeySchema"]} == {"PK": "HASH", "SK": "RANGE"}
    assert props["TimeToLiveSpecification"] == {"AttributeName": "ttl", "Enabled": True}
    assert props["PointInTimeRecoverySpecification"]["PointInTimeRecoveryEnabled"] is True
    assert table["DeletionPolicy"] == "Retain"


def test_cors_allows_only_reads_from_the_dashboard_origin(resources):
    cors = resources["HttpApi"]["Properties"]["CorsConfiguration"]
    assert cors["AllowOrigins"] == [{"Ref": "AllowedOrigin"}]
    assert "*" not in cors["AllowOrigins"]
    assert set(cors["AllowMethods"]) == {"GET", "OPTIONS"}


def test_functions_get_table_and_retention(template):
    env = template["Globals"]["Function"]["Environment"]["Variables"]
    assert env == {"TABLE_NAME": {"Ref": "MetricsTable"}, "RETENTION_DAYS": {"Ref": "RetentionDays"}}


def test_every_function_has_a_log_group_with_retention(resources):
    groups = [v["Properties"] for v in resources.values() if v["Type"] == "AWS::Logs::LogGroup"]
    named = {g["LogGroupName"]["Fn::Sub"] for g in groups if "LogGroupName" in g}
    assert named == {f"/aws/lambda/${{{fn}}}" for fn in functions(resources)}
    assert all(g["RetentionInDays"] == {"Ref": "LogRetentionDays"} for g in groups)
