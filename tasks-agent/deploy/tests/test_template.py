"""Checks on deploy/template.yaml that cfn-lint can't make: that it matches the app's code."""

import fnmatch
import re

from .conftest import DEPLOY, PROJECT

CACHING_DISABLED = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"
ALL_VIEWER_EXCEPT_HOST = "b689b0a8-53d0-40ab-baf2-68738e2966ac"


def env(resources):
    return resources["AgentFunction"]["Properties"]["Environment"]["Variables"]


def agent_paths(distribution):
    return [b["PathPattern"] for b in distribution["CacheBehaviors"] if b["TargetOriginId"] == "agent"]


def source(*parts):
    return "\n".join(p.read_text() for part in parts for p in sorted((PROJECT / part).rglob("*.py")))


def test_every_app_setting_in_the_template_is_one_the_app_reads(resources):
    code = source("tasks_agent")
    for name in env(resources):
        if name.startswith(("TASKS_", "OPENAI_")):
            assert f'"{name}"' in code, f"{name} is set on the function but nothing reads it"


def test_streaming_is_on_end_to_end(resources, distribution):
    assert resources["FunctionUrl"]["Properties"]["InvokeMode"] == "RESPONSE_STREAM"
    variables = env(resources)
    assert variables["AWS_LWA_INVOKE_MODE"] == "response_stream"
    assert variables["AWS_LAMBDA_EXEC_WRAPPER"] == "/opt/bootstrap"
    chat = next(b for b in distribution["CacheBehaviors"] if b["PathPattern"] == "/chat*")
    assert chat["Compress"] is False
    assert chat["CachePolicyId"] == CACHING_DISABLED
    assert chat["OriginRequestPolicyId"] == ALL_VIEWER_EXCEPT_HOST  # the function URL needs its own Host
    assert "POST" in chat["AllowedMethods"]


def test_every_api_route_is_routed_to_the_function(distribution):
    routes = set(re.findall(r'@app\.(?:get|post)\("([^"]+)"', (PROJECT / "tasks_agent/api.py").read_text()))
    assert {"/chat", "/chat/stream", "/chat/{thread_id}/confirm", "/chat/{thread_id}/confirm/stream", "/healthz"} <= routes
    patterns = agent_paths(distribution)
    for route in routes:
        path = route.replace("{thread_id}", "abc123")
        assert any(fnmatch.fnmatchcase(path, p) for p in patterns), f"{route} would be served from S3"


def test_the_panel_calls_only_routed_paths(distribution):
    client = (PROJECT / "web/src/api/client.ts").read_text()
    urls = re.findall(r'[`"](/chat[^`"]*)[`"]', client)
    assert urls, "no API paths found in the web client"
    for url in urls:
        path = re.sub(r"\$\{[^}]+\}", "abc123", url)
        assert any(fnmatch.fnmatchcase(path, p) for p in agent_paths(distribution)), url


def test_cloudfront_sends_the_same_secret_the_app_checks(template, resources, distribution):
    agent = next(o for o in distribution["Origins"] if o["Id"] == "agent")
    header = {h["HeaderName"]: h["HeaderValue"] for h in agent["OriginCustomHeaders"]}
    assert header == {"X-Origin-Verify": {"Ref": "OriginVerifySecret"}}
    assert env(resources)["TASKS_AGENT_ORIGIN_SECRET"] == {"Ref": "OriginVerifySecret"}
    assert 'ORIGIN_HEADER = "X-Origin-Verify"' in (PROJECT / "tasks_agent/api.py").read_text()
    secret = template["Parameters"]["OriginVerifySecret"]
    assert secret["NoEcho"] is True and secret["MinLength"] >= 32


def test_healthz_is_open_for_the_adapter_readiness_check(resources):
    assert env(resources)["AWS_LWA_READINESS_CHECK_PATH"] == "/healthz"
    assert 'OPEN_PATHS = frozenset({"/healthz"})' in (PROJECT / "tasks_agent/api.py").read_text()


def test_lambda_gives_up_before_cloudfront_does(resources, distribution):
    agent = next(o for o in distribution["Origins"] if o["Id"] == "agent")
    assert resources["AgentFunction"]["Properties"]["Timeout"] <= agent["CustomOriginConfig"]["OriginReadTimeout"]


def test_table_matches_the_dynamodb_saver(resources):
    table = resources["CheckpointTable"]["Properties"]
    assert [k["AttributeName"] for k in table["KeySchema"]] == ["pk", "sk"]
    assert table["TimeToLiveSpecification"] == {"AttributeName": "expires_at", "Enabled": True}
    saver = (PROJECT / "tasks_agent/dynamo_checkpoint.py").read_text()
    assert '"expires_at"' in saver and 'Key("pk")' in saver and 'Key("sk")' in saver
    assert env(resources)["TASKS_AGENT_CHECKPOINT_TABLE"] == {"Ref": "CheckpointTable"}
    assert env(resources)["TASKS_AGENT_PAUSE_TTL"] == {"Ref": "PauseTtlSeconds"}


def test_function_role_covers_the_saver_calls_and_nothing_wider(resources):
    statements = resources["FunctionRole"]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"]
    dynamo = next(s for s in statements if isinstance(s, dict) and s.get("Sid") == "Checkpoints")
    saver = (PROJECT / "tasks_agent/dynamo_checkpoint.py").read_text()
    needed = {"get_item": "GetItem", "put_item": "PutItem", "query": "Query", "batch_writer": "BatchWriteItem"}
    for call, action in needed.items():
        assert f".{call}(" in saver
        assert f"dynamodb:{action}" in dynamo["Action"]
    assert dynamo["Resource"] == {"Fn::GetAtt": ["CheckpointTable", "Arn"]}
    plain = [s for s in statements if "Action" in s]
    conditional = [s["Fn::If"][1] for s in statements if "Fn::If" in s]
    actions = [a for s in plain + conditional for a in ([s["Action"]] if isinstance(s["Action"], str) else s["Action"])]
    assert actions and not any("*" in a for a in actions)
    assert conditional == [
        {"Sid": "OpenAiKey", "Effect": "Allow", "Action": "secretsmanager:GetSecretValue",
         "Resource": {"Ref": "OpenAiApiKeySecretArn"}}
    ]


def test_package_matches_the_function(resources):
    props = resources["AgentFunction"]["Properties"]
    build = (DEPLOY / "build.sh").read_text()
    assert props["Handler"] == "run.sh" and (DEPLOY / "run.sh").stat().st_mode & 0o111
    assert props["Architectures"] == ["arm64"] and "manylinux2014_aarch64" in build
    assert "LambdaAdapterLayerArm64" in props["Layers"][0]["Fn::Sub"]
    assert props["Runtime"] == f"python{re.search(r'LAMBDA_PYTHON:-([0-9.]+)', build).group(1)}"
    assert "tasks_agent.api:app" in (DEPLOY / "run.sh").read_text()


def test_web_bucket_is_private_and_read_only_by_this_distribution(resources):
    block = resources["WebBucket"]["Properties"]["PublicAccessBlockConfiguration"]
    assert all(block.values())
    read = resources["WebBucketPolicy"]["Properties"]["PolicyDocument"]["Statement"][0]
    assert read["Principal"] == {"Service": "cloudfront.amazonaws.com"} and read["Action"] == "s3:GetObject"
    assert "${Distribution}" in read["Condition"]["StringEquals"]["AWS:SourceArn"]["Fn::Sub"]


def test_openai_needs_a_secret(template):
    rule = template["Rules"]["OpenAiNeedsAKey"]
    assert rule["RuleCondition"] == {"Fn::Equals": [{"Ref": "LlmProvider"}, "openai"]}
    assert template["Parameters"]["LlmProvider"]["Default"] == "offline"
