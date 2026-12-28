"""Static checks on the one-time deploy roles and on the deploy workflow."""

import re

import pytest
import yaml

from .conftest import DEPLOY, PROJECT, load

WORKFLOW = PROJECT.parent / ".github" / "workflows" / "spring-kafka-orders-deploy.yml"


@pytest.fixture(scope="module")
def roles():
    return load(DEPLOY / "github-oidc-role.yaml")


@pytest.fixture(scope="module")
def workflow():
    return yaml.safe_load(WORKFLOW.read_text())


def statements(roles, name):
    props = roles["Resources"][name]["Properties"]
    return {s["Sid"]: s for p in props["Policies"] for s in p["PolicyDocument"]["Statement"]}


def as_list(value):
    return value if isinstance(value, list) else [value]


def test_only_the_protected_environment_can_assume_the_deploy_role(roles, workflow):
    (trust,) = roles["Resources"]["DeployRole"]["Properties"]["AssumeRolePolicyDocument"]["Statement"]
    assert trust["Action"] == "sts:AssumeRoleWithWebIdentity"
    condition = trust["Condition"]["StringEquals"]
    assert condition["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"
    assert condition["token.actions.githubusercontent.com:sub"] == {
        "Fn::Sub": "repo:${GitHubRepository}:environment:${DeployEnvironment}"}
    # The workflow's deploy job runs in exactly that environment.
    assert workflow["jobs"]["deploy"]["environment"] == roles["Parameters"]["DeployEnvironment"]["Default"]


def test_deploy_role_can_only_push_drive_the_stack_and_read_its_token(roles):
    by_sid = statements(roles, "DeployRole")
    assert set(by_sid) == {"EcrLogin", "PushImage", "Stack", "PassExecutionRoleToCloudFormationOnly",
                           "WaitForService", "ReadAdminTokenForSmokeTest"}
    assert by_sid["EcrLogin"]["Action"] == "ecr:GetAuthorizationToken"  # the one "*" resource
    assert by_sid["PushImage"]["Resource"] == {"Fn::GetAtt": ["Repository", "Arn"]}
    assert by_sid["Stack"]["Resource"]["Fn::Sub"].endswith(":stack/${ProjectName}/*")
    passing = by_sid["PassExecutionRoleToCloudFormationOnly"]
    assert passing["Resource"] == {"Fn::GetAtt": ["ExecutionRole", "Arn"]}
    assert passing["Condition"]["StringEquals"]["iam:PassedToService"] == "cloudformation.amazonaws.com"
    # The service stack names its secret <stack>/admin-token (template test checks that side).
    assert by_sid["ReadAdminTokenForSmokeTest"]["Resource"]["Fn::Sub"].endswith(":secret:${ProjectName}/admin-token-*")
    for sid, statement in by_sid.items():
        if statement["Resource"] == "*":
            assert sid == "EcrLogin"


# Actions with no resource-level permissions, or on resources whose generated names can't be
# matched (security groups, load balancers), are the only ones allowed on "*".
UNSCOPED = {"GenerateSecret", "Networking", "SecurityGroups", "TaskDefinitions", "LoadBalancer"}
# List calls that only accept the account-wide log-group ARN.
ACCOUNT_WIDE = {"DescribeLogGroups"}


def test_execution_role_is_scoped_to_the_stacks_names(roles):
    by_sid = statements(roles, "ExecutionRole")
    for sid, statement in by_sid.items():
        for action in as_list(statement["Action"]):
            assert action != "*" and not action.endswith(":*"), sid
            assert not action.startswith("iam:") or statement["Resource"] != "*", sid
        if statement["Resource"] == "*":
            assert sid in UNSCOPED, sid
            continue
        if sid in ACCOUNT_WIDE:
            assert as_list(statement["Action"]) == ["logs:DescribeLogGroups"]
            continue
        for resource in as_list(statement["Resource"]):
            text = resource["Fn::Sub"]
            assert "${ProjectName}" in text or ":secret:rds!db-" in text or "aws-service-role" in text, sid


def test_stack_roles_can_only_be_passed_to_ecs_and_lambda(roles):
    passing = statements(roles, "ExecutionRole")["PassStackRolesToEcsAndLambdaOnly"]
    assert passing["Resource"]["Fn::Sub"].endswith(":role/${ProjectName}-*")
    assert sorted(passing["Condition"]["StringEquals"]["iam:PassedToService"]) == [
        "ecs-tasks.amazonaws.com", "lambda.amazonaws.com"]
    linked = statements(roles, "ExecutionRole")["ServiceLinkedRoles"]
    assert "iam:AWSServiceName" in linked["Condition"]["StringEquals"]


def test_execution_role_covers_every_resource_type_in_the_service_stack(roles, template):
    granted = {a.split(":")[0] for s in statements(roles, "ExecutionRole").values() for a in as_list(s["Action"])}
    service_prefix = {
        "EC2": "ec2", "MSK": "kafka", "IAM": "iam", "Lambda": "lambda", "RDS": "rds", "SecretsManager": "secretsmanager",
        "Logs": "logs", "ECS": "ecs", "ElasticLoadBalancingV2": "elasticloadbalancing", "SNS": "sns", "CloudWatch": "cloudwatch",
    }
    for name, resource in template["Resources"].items():
        kind = resource["Type"]
        if kind.startswith("Custom::"):
            continue
        assert service_prefix[kind.split("::")[1]] in granted, name


def test_repository_is_named_like_the_stack_and_keeps_tags(roles, workflow):
    repo = roles["Resources"]["Repository"]["Properties"]
    assert repo["RepositoryName"] == {"Ref": "ProjectName"}
    assert repo["ImageTagMutability"] == "IMMUTABLE"
    # The workflow pushes to $STACK and deploys the stack $STACK: one name for both.
    assert "'spring-kafka-orders'" in workflow["env"]["STACK"]
    assert roles["Parameters"]["ProjectName"]["Default"] == "spring-kafka-orders"


def test_deploy_runs_only_on_main_with_a_role_and_never_on_pull_requests(workflow):
    deploy = workflow["jobs"]["deploy"]
    assert "github.event_name != 'pull_request'" in deploy["if"]
    assert "github.ref == 'refs/heads/main'" in deploy["if"]
    assert "vars.ORDERS_DEPLOY_ROLE_ARN != ''" in deploy["if"]
    assert deploy["permissions"] == {"contents": "read", "id-token": "write"}
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["cancel-in-progress"] is False
    assert "ORDERS_DEPLOY_ROLE_ARN == ''" in workflow["jobs"]["not-configured"]["if"]


def test_workflow_passes_every_required_template_parameter(workflow, template):
    deploy = next(s["run"] for s in workflow["jobs"]["deploy"]["steps"] if s.get("name") == "Deploy the stack")
    passed = set(re.findall(r'"(\w+)=', deploy))
    required = {name for name, p in template["Parameters"].items() if "Default" not in p}
    assert required <= passed
    assert passed <= set(template["Parameters"])


def test_smoke_test_uses_the_token_from_secrets_manager_and_masks_it(workflow):
    smoke = next(s["run"] for s in workflow["jobs"]["deploy"]["steps"] if s.get("name", "").startswith("Smoke test"))
    assert "secretsmanager get-secret-value" in smoke
    assert smoke.index("::add-mask::") < smoke.index("scripts/smoke-test.sh")
    assert "SMOKE_METRICS=hidden" in smoke  # the load balancer hides /actuator/prometheus
