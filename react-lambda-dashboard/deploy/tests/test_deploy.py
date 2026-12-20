"""Security and wiring checks on the deploy templates and the deploy workflow.

cfn-lint covers schema validity; these pin the decisions that matter: nothing
public, the role usable only from one GitHub environment, and the workflow and
templates agreeing on names.
"""

import json
from pathlib import Path

import pytest
import yaml
from cfnlint.decode import decode

DEPLOY = Path(__file__).resolve().parents[1]
WORKFLOW = DEPLOY.parents[1] / ".github" / "workflows" / "dashboard-deploy.yml"


def load(name):
    tpl, errors = decode(str(DEPLOY / name))
    assert not errors, errors
    return tpl


@pytest.fixture(scope="module")
def hosting():
    return load("frontend-hosting.yaml")


@pytest.fixture(scope="module")
def role_tpl():
    return load("github-oidc-role.yaml")


@pytest.fixture(scope="module")
def workflow():
    return yaml.safe_load(WORKFLOW.read_text())


def statements(role_tpl):
    (policy,) = role_tpl["Resources"]["DeployRole"]["Properties"]["Policies"]
    return {s["Sid"]: s for s in policy["PolicyDocument"]["Statement"]}


def as_list(value):
    return value if isinstance(value, list) else [value]


# --- hosting ------------------------------------------------------------------


def test_site_bucket_is_private_and_encrypted(hosting):
    props = hosting["Resources"]["SiteBucket"]["Properties"]
    assert all(props["PublicAccessBlockConfiguration"].values())
    assert props["OwnershipControls"]["Rules"][0]["ObjectOwnership"] == "BucketOwnerEnforced"
    assert props["BucketEncryption"]["ServerSideEncryptionConfiguration"]


def test_only_this_distribution_can_read_the_bucket(hosting):
    stmts = hosting["Resources"]["SiteBucketPolicy"]["Properties"]["PolicyDocument"]["Statement"]
    allows = [s for s in stmts if s["Effect"] == "Allow"]
    assert len(allows) == 1
    (allow,) = allows
    assert allow["Principal"] == {"Service": "cloudfront.amazonaws.com"}
    assert allow["Action"] == "s3:GetObject"
    assert "${Distribution}" in json.dumps(allow["Condition"]["StringEquals"]["AWS:SourceArn"])
    deny = next(s for s in stmts if s["Effect"] == "Deny")
    assert deny["Condition"] == {"Bool": {"aws:SecureTransport": "false"}}


def test_distribution_is_https_only_with_spa_fallback(hosting):
    config = hosting["Resources"]["Distribution"]["Properties"]["DistributionConfig"]
    assert config["DefaultCacheBehavior"]["ViewerProtocolPolicy"] == "redirect-to-https"
    assert config["DefaultCacheBehavior"]["AllowedMethods"] == ["GET", "HEAD"]
    assert {r["ErrorCode"]: r["ResponsePagePath"] for r in config["CustomErrorResponses"]} == {
        403: "/index.html",
        404: "/index.html",
    }
    assert config["Origins"][0]["OriginAccessControlId"] == {"Fn::GetAtt": ["OriginAccessControl", "Id"]}


def test_csp_allows_no_inline_code(hosting):
    headers = hosting["Resources"]["SecurityHeaders"]["Properties"]["ResponseHeadersPolicyConfig"]
    csp = headers["SecurityHeadersConfig"]["ContentSecurityPolicy"]["ContentSecurityPolicy"]
    assert "unsafe-inline" not in csp and "unsafe-eval" not in csp
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp


def test_hosting_outputs_used_by_the_workflow(hosting, workflow):
    script = json.dumps(workflow["jobs"]["deploy"])
    for output in hosting["Outputs"]:
        assert output in script, f"workflow does not read the {output} output"


# --- OIDC role ----------------------------------------------------------------


def test_role_trusts_only_one_repo_environment(role_tpl, workflow):
    (stmt,) = role_tpl["Resources"]["DeployRole"]["Properties"]["AssumeRolePolicyDocument"]["Statement"]
    cond = stmt["Condition"]["StringEquals"]
    assert cond["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"
    assert cond["token.actions.githubusercontent.com:sub"] == {
        "Fn::Sub": "repo:${GitHubRepository}:environment:${DeployEnvironment}"
    }
    assert "StringLike" not in stmt["Condition"]  # no wildcards on the subject
    env_default = role_tpl["Parameters"]["DeployEnvironment"]["Default"]
    assert workflow["jobs"]["deploy"]["environment"]["name"] == env_default


def test_stack_prefix_matches_the_workflow(role_tpl, workflow):
    assert role_tpl["Parameters"]["StackPrefix"]["Default"] == workflow["env"]["STACK_PREFIX"]


def test_no_wildcard_actions(role_tpl):
    # lambda:* is the one service-wide grant, and only on functions named <prefix>-*.
    for sid, stmt in statements(role_tpl).items():
        for action in as_list(stmt["Action"]):
            if action == "lambda:*":
                assert sid == "Functions"
                continue
            assert "*" not in action, (sid, action)


def test_pass_role_is_limited_to_lambda(role_tpl):
    stmts = statements(role_tpl)
    assert stmts["PassFunctionRolesToLambdaOnly"]["Condition"] == {
        "StringEquals": {"iam:PassedToService": "lambda.amazonaws.com"}
    }
    passing = [s for s in stmts.values() if "iam:PassRole" in as_list(s["Action"])]
    assert len(passing) == 1


@pytest.mark.parametrize("sid", ["Stacks", "Functions", "FunctionRoles", "Table", "SiteBucket"])
def test_resource_statements_are_scoped_to_the_stack_prefix(role_tpl, sid):
    resources = json.dumps(statements(role_tpl)[sid]["Resource"])
    assert "${StackPrefix}-*" in resources
    assert '"*"' not in resources


def test_smoke_test_may_only_post_events(role_tpl):
    stmt = statements(role_tpl)["SmokeTestIngest"]
    assert stmt["Action"] == "execute-api:Invoke"
    assert stmt["Resource"]["Fn::Sub"].endswith("/POST/events")


# --- workflow -------------------------------------------------------------------


def test_workflow_default_token_is_read_only(workflow):
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["jobs"]["check"].get("permissions") is None


def test_only_the_deploy_job_gets_an_oidc_token(workflow):
    for name, job in workflow["jobs"].items():
        has_token = (job.get("permissions") or {}).get("id-token") == "write"
        assert has_token == (name == "deploy"), name


def test_deploy_runs_only_from_main_when_configured(workflow):
    condition = workflow["jobs"]["deploy"]["if"]
    assert "github.ref == 'refs/heads/main'" in condition
    assert "github.event_name != 'pull_request'" in condition
    assert "vars.DASHBOARD_DEPLOY_ROLE_ARN != ''" in condition
    assert workflow["jobs"]["deploy"]["needs"] == "check"


def test_deploys_are_never_cancelled_midway(workflow):
    assert workflow["concurrency"]["cancel-in-progress"] is False
