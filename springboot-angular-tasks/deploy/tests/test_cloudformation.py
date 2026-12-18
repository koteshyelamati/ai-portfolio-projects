"""Checks on deploy/cloudformation.yml beyond what cfn-lint covers: the security and
routing decisions the deployment depends on, so a later edit can't quietly undo them."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from cfnlint.decode import decode

DEPLOY = Path(__file__).resolve().parents[1]
TEMPLATE_PATH = DEPLOY / "cloudformation.yml"
FUNCTION_PATH = DEPLOY / "spa-rewrite.js"
BACKEND_DOCKERFILE = DEPLOY.parent / "backend" / "Dockerfile"

CACHING_DISABLED = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"


@pytest.fixture(scope="module")
def template():
    tpl, errors = decode(str(TEMPLATE_PATH))
    assert not errors, errors
    return tpl


@pytest.fixture(scope="module")
def resources(template):
    return template["Resources"]


def props(resources, name):
    return resources[name]["Properties"]


def distribution(resources):
    return props(resources, "Distribution")["DistributionConfig"]


# ------------------------------------------------------------------ CloudFront function

def test_inline_function_code_matches_source_file(resources):
    inline = props(resources, "SpaRewriteFunction")["FunctionCode"]
    assert inline.strip() == FUNCTION_PATH.read_text().strip()


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        ("/", "/index.html"),
        ("/board", "/index.html"),
        ("/board/42", "/index.html"),
        ("/tasks/42/edit", "/index.html"),
        ("/v1.2/settings", "/index.html"),  # dot in a directory, not the file name
        ("/index.html", "/index.html"),
        ("/main-OP6SR6TA.js", "/main-OP6SR6TA.js"),
        ("/styles-YF3KNJT7.css", "/styles-YF3KNJT7.css"),
        ("/favicon.ico", "/favicon.ico"),
        ("/media/logo.svg", "/media/logo.svg"),
    ],
)
def test_spa_rewrite_function(uri, expected):
    script = (
        FUNCTION_PATH.read_text()
        + "\nconst out = handler({request: {uri: process.argv[1], headers: {}}});"
        + "\nprocess.stdout.write(JSON.stringify(out));"
    )
    result = subprocess.run(
        ["node", "-e", script, uri], capture_output=True, text=True, check=True
    )
    assert json.loads(result.stdout)["uri"] == expected


# ------------------------------------------------------------------ routing

def test_api_behaviour_goes_to_alb_uncached_with_all_methods(resources):
    behaviours = {b["PathPattern"]: b for b in distribution(resources)["CacheBehaviors"]}
    api = behaviours["/api/*"]
    assert api["TargetOriginId"] == "api"
    assert api["CachePolicyId"] == CACHING_DISABLED
    assert {"POST", "PUT", "PATCH", "DELETE"} <= set(api["AllowedMethods"])
    assert "FunctionAssociations" not in api


def test_deep_link_rewrite_only_on_spa_behaviour(resources):
    dist = distribution(resources)
    default = dist["DefaultCacheBehavior"]
    assert default["TargetOriginId"] == "spa"
    [assoc] = default["FunctionAssociations"]
    assert assoc["EventType"] == "viewer-request"
    # A distribution-wide 404 -> index.html page would also replace the API's JSON 404s.
    assert "CustomErrorResponses" not in dist


def test_alb_only_serves_requests_carrying_the_cloudfront_secret(resources):
    [default_action] = props(resources, "HttpListener")["DefaultActions"]
    assert default_action["Type"] == "fixed-response"
    assert default_action["FixedResponseConfig"]["StatusCode"] == "403"

    conditions = {c["Field"]: c for c in props(resources, "ApiListenerRule")["Conditions"]}
    header = conditions["http-header"]["HttpHeaderConfig"]
    assert header["HttpHeaderName"] == "X-Origin-Verify"
    assert header["Values"] == [{"Ref": "OriginVerifySecret"}]

    [api_origin] = [o for o in distribution(resources)["Origins"] if o["Id"] == "api"]
    sent = {h["HeaderName"]: h["HeaderValue"] for h in api_origin["OriginCustomHeaders"]}
    assert sent["X-Origin-Verify"] == {"Ref": "OriginVerifySecret"}


def test_origin_secret_is_not_echoed(template):
    param = template["Parameters"]["OriginVerifySecret"]
    assert param["NoEcho"] is True
    assert param["MinLength"] >= 32


# ------------------------------------------------------------------ network isolation

def ingress_sources(resources, sg):
    return [r.get("SourceSecurityGroupId") or r.get("CidrIp")
            for r in props(resources, sg)["SecurityGroupIngress"]]


def test_api_tasks_only_reachable_from_alb(resources):
    assert ingress_sources(resources, "ApiSecurityGroup") == [{"Ref": "AlbSecurityGroup"}]


def test_database_only_reachable_from_api_tasks(resources):
    assert ingress_sources(resources, "DbSecurityGroup") == [{"Ref": "ApiSecurityGroup"}]


# ------------------------------------------------------------------ data protection

def test_database_is_private_encrypted_and_snapshotted(resources):
    db = resources["Database"]
    p = db["Properties"]
    assert p["PubliclyAccessible"] is False
    assert p["StorageEncrypted"] is True
    assert p["ManageMasterUserPassword"] is True
    assert "MasterUserPassword" not in p
    assert db["DeletionPolicy"] == "Snapshot"
    assert db["UpdateReplacePolicy"] == "Snapshot"


def test_spa_bucket_is_private_and_readable_only_by_this_distribution(resources):
    block = props(resources, "SpaBucket")["PublicAccessBlockConfiguration"]
    assert all(block[k] is True for k in
               ("BlockPublicAcls", "BlockPublicPolicy", "IgnorePublicAcls", "RestrictPublicBuckets"))

    [statement] = props(resources, "SpaBucketPolicy")["PolicyDocument"]["Statement"]
    assert statement["Principal"] == {"Service": "cloudfront.amazonaws.com"}
    assert statement["Action"] == "s3:GetObject"
    source_arn = statement["Condition"]["StringEquals"]["AWS:SourceArn"]
    assert "${Distribution}" in source_arn["Fn::Sub"]


# ------------------------------------------------------------------ API task wiring

def api_container(resources):
    [container] = props(resources, "ApiTaskDefinition")["ContainerDefinitions"]
    return container


def test_api_runs_prod_profile_with_db_credentials_from_secrets_manager(resources):
    c = api_container(resources)
    env = {e["Name"]: e["Value"] for e in c["Environment"]}
    assert env["SPRING_PROFILES_ACTIVE"] == "prod"
    assert "jdbc:postgresql://" in env["DATABASE_URL"]["Fn::Sub"]

    secrets = {s["Name"]: s["ValueFrom"]["Fn::Sub"] for s in c["Secrets"]}
    assert secrets["DATABASE_USERNAME"].endswith(":username::")
    assert secrets["DATABASE_PASSWORD"].endswith(":password::")
    assert all("Database.MasterUserSecret.SecretArn" in v for v in secrets.values())
    # Credentials never appear as plain environment variables.
    assert not {"DATABASE_USERNAME", "DATABASE_PASSWORD"} & env.keys()


def test_execution_role_can_read_only_the_db_secret(resources):
    [policy] = props(resources, "TaskExecutionRole")["Policies"]
    [statement] = policy["PolicyDocument"]["Statement"]
    assert statement["Action"] == "secretsmanager:GetSecretValue"
    assert statement["Resource"] == {"Fn::GetAtt": ["Database", "MasterUserSecret.SecretArn"]}


def test_health_checks_use_spring_probes(resources):
    c = api_container(resources)
    assert "/actuator/health/liveness" in c["HealthCheck"]["Command"][1]
    assert "/actuator/health/liveness" in BACKEND_DOCKERFILE.read_text()
    assert props(resources, "ApiTargetGroup")["HealthCheckPath"] == "/actuator/health/readiness"


def test_failed_deployments_roll_back(resources):
    breaker = props(resources, "ApiService")["DeploymentConfiguration"]["DeploymentCircuitBreaker"]
    assert breaker == {"Enable": True, "Rollback": True}
