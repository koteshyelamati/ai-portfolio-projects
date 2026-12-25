"""Static checks on the GitHub OIDC deploy roles and the deploy workflow."""

from pathlib import Path

import pytest
import yaml

from .test_template import CfnLoader

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT.parent / ".github" / "workflows" / "s3-glue-pipeline-deploy.yml"


@pytest.fixture(scope="module")
def roles():
    return yaml.load((ROOT / "deploy" / "github-oidc-role.yaml").read_text(), Loader=CfnLoader)


def statements(roles, name):
    props = roles["Resources"][name]["Properties"]
    return [s for p in props["Policies"] for s in p["PolicyDocument"]["Statement"]]


def as_list(value):
    return value if isinstance(value, list) else [value]


def test_only_the_protected_environment_can_assume_the_deploy_role(roles):
    trust = roles["Resources"]["DeployRole"]["Properties"]["AssumeRolePolicyDocument"]["Statement"]
    assert len(trust) == 1 and trust[0]["Action"] == "sts:AssumeRoleWithWebIdentity"
    condition = trust[0]["Condition"]["StringEquals"]
    assert condition["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"
    assert condition["token.actions.githubusercontent.com:sub"] == {
        "Fn::Sub": "repo:${GitHubRepository}:environment:${DeployEnvironment}"}


def test_deploy_role_can_only_drive_the_stack(roles):
    by_sid = {s["Sid"]: s for s in statements(roles, "DeployRole")}
    assert set(by_sid) == {"Stack", "PassExecutionRoleToCloudFormationOnly", "UploadJobCode", "ReadJob"}
    assert by_sid["Stack"]["Resource"]["Fn::Sub"].endswith(":stack/${ProjectName}/*")
    passing = by_sid["PassExecutionRoleToCloudFormationOnly"]
    assert passing["Resource"] == {"Fn::GetAtt": "ExecutionRole.Arn"}
    assert passing["Condition"]["StringEquals"]["iam:PassedToService"] == "cloudformation.amazonaws.com"
    for resource in as_list(by_sid["UploadJobCode"]["Resource"]):
        assert resource["Fn::Sub"].endswith(("/artifacts/*", "/glue/*"))


def test_execution_role_is_scoped_to_the_project(roles):
    trust = roles["Resources"]["ExecutionRole"]["Properties"]["AssumeRolePolicyDocument"]["Statement"][0]
    assert trust["Principal"] == {"Service": "cloudformation.amazonaws.com"}
    for statement in statements(roles, "ExecutionRole"):
        for action in as_list(statement["Action"]):
            assert action != "*" and not action.endswith(":*"), statement["Sid"]
        for resource in as_list(statement["Resource"]):
            text = str(resource)
            assert resource != "*", statement["Sid"]
            if statement["Sid"] not in ("DescribeLogGroups",):
                assert "${ProjectName}" in text or "${Db}" in text or text.endswith(":catalog'}"), statement["Sid"]
    passing = next(s for s in statements(roles, "ExecutionRole") if s["Sid"] == "PassJobRolesToGlueOnly")
    assert passing["Condition"]["StringEquals"]["iam:PassedToService"] == "glue.amazonaws.com"


def test_workflow_deploys_only_from_main_when_configured():
    workflow = yaml.safe_load(WORKFLOW.read_text())
    jobs = workflow["jobs"]
    deploy = jobs["deploy"]
    assert "refs/heads/main" in deploy["if"] and "vars.PIPELINE_DEPLOY_ROLE_ARN != ''" in deploy["if"]
    assert deploy["environment"] == "pipeline-production"  # matches the role's DeployEnvironment default
    assert deploy["permissions"]["id-token"] == "write"
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["cancel-in-progress"] is False
    script = "\n".join(step.get("run", "") for step in deploy["steps"])
    assert "--role-arn" in script  # CloudFormation acts with the execution role
    for path in ("glue/orders_job.py", "glue/orders_spark_job.py", "orders_pipeline-0.1.0-py3-none-any.whl"):
        assert path in script
    assert "vars.PIPELINE_DEPLOY_ROLE_ARN == ''" in jobs["not-configured"]["if"]


def test_wheel_key_matches_the_stack_default():
    template = yaml.load((ROOT / "deploy" / "template.yaml").read_text(), Loader=CfnLoader)
    assert template["Parameters"]["PipelineWheelKey"]["Default"] == "artifacts/orders_pipeline-0.1.0-py3-none-any.whl"
    assert 'version = "0.1.0"' in (ROOT / "pyproject.toml").read_text()
