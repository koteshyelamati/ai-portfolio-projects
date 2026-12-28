"""Static checks on deploy/template.yaml that cfn-lint can't know about: that the stack and the
service agree on names (topics, groups, metrics, env vars) and that every grant is scoped."""

import re

import pytest

from .conftest import PROJECT


def resources(template, kind):
    return {name: r["Properties"] for name, r in template["Resources"].items() if r["Type"] == kind}


def as_list(value):
    return value if isinstance(value, list) else [value]


@pytest.fixture(scope="module")
def container(template):
    (definition,) = template["Resources"]["TaskDefinition"]["Properties"]["ContainerDefinitions"]
    return definition


def env(container):
    return {e["Name"]: e["Value"] for e in container["Environment"]}


def secrets(container):
    return {s["Name"]: s["ValueFrom"] for s in container["Secrets"]}


def statements(template, role):
    props = template["Resources"][role]["Properties"]
    return {s["Sid"]: s for p in props["Policies"] for s in p["PolicyDocument"]["Statement"] if "Sid" in s}


def sub_text(value):
    """The format string of a !Sub, with or without a variable map."""
    sub = value["Fn::Sub"]
    return sub[0] if isinstance(sub, list) else sub


# ---------------------------------------------------------------- network


def ingress(template, group):
    return template["Resources"][group]["Properties"]["SecurityGroupIngress"]


@pytest.mark.parametrize("group, port, source", [
    ("ServiceSecurityGroup", 8080, "AlbSecurityGroup"),
    ("DbSecurityGroup", 5432, "ServiceSecurityGroup"),
    ("KafkaSecurityGroup", 9098, "ServiceSecurityGroup"),
])
def test_private_tiers_only_accept_the_tier_in_front(template, group, port, source):
    (rule,) = ingress(template, group)
    assert (rule["FromPort"], rule["ToPort"]) == (port, port)
    assert rule["SourceSecurityGroupId"] == {"Ref": source}
    assert "CidrIp" not in rule


def test_only_the_load_balancer_is_public(template):
    for name, props in resources(template, "AWS::EC2::SecurityGroup").items():
        public = [r for r in props["SecurityGroupIngress"] if r.get("CidrIp") == "0.0.0.0/0"]
        if name == "AlbSecurityGroup":
            assert sorted(r["FromPort"] for r in public) == [80, 443]
        else:
            assert not public, name
    assert template["Resources"]["Database"]["Properties"]["PubliclyAccessible"] is False


# ---------------------------------------------------------------- Kafka


def test_msk_accepts_iam_auth_only(template):
    auth = template["Resources"]["KafkaCluster"]["Properties"]["ClientAuthentication"]
    assert auth == {"Sasl": {"Iam": {"Enabled": True}}}


def test_the_service_uses_the_aws_profile_and_the_iam_brokers(container, aws_profile):
    variables = env(container)
    assert variables["SPRING_PROFILES_ACTIVE"].split(",") == ["postgres", "aws"]
    assert variables["KAFKA_BOOTSTRAP_SERVERS"] == {"Fn::GetAtt": ["BootstrapBrokers", "Brokers"]}
    assert aws_profile["spring"]["kafka"]["properties"]["sasl.mechanism"] == "AWS_MSK_IAM"


def _arn_names(statement, kind):
    names = []
    for resource in statement["Resource"]:
        text = sub_text(resource)
        prefix = f":{kind}/${{AWS::StackName}}-kafka/${{ClusterUuid}}/"
        assert prefix in text, text
        names.append(text.split(prefix, 1)[1])
    return names


def test_task_role_covers_exactly_the_services_topics(template, app_config):
    topic = app_config["orders"]["topic"]
    by_sid = statements(template, "TaskRole")
    assert sorted(_arn_names(by_sid["Topics"], "topic")) == sorted([topic, f"{topic}.DLT"])
    # The cluster name in the ARNs is the one the cluster gets.
    assert template["Resources"]["KafkaCluster"]["Properties"]["ClusterName"] == {"Fn::Sub": "${AWS::StackName}-kafka"}


def test_task_role_covers_exactly_the_listener_groups(template):
    sources = (PROJECT / "src/main/java").rglob("*.java")
    groups = {g for f in sources for g in re.findall(r'@KafkaListener\([^)]*groupId\s*=\s*"([^"]+)"', f.read_text())}
    assert groups == {"orders-payments", "orders-projection"}
    assert sorted(_arn_names(statements(template, "TaskRole")["ConsumerGroups"], "group")) == sorted(groups)


def test_task_role_has_no_wildcards_except_metrics_by_namespace(template):
    for sid, statement in statements(template, "TaskRole").items():
        for action in as_list(statement["Action"]):
            assert "*" not in action, sid
        if statement["Resource"] == "*":
            assert sid == "PutOwnMetrics"
            assert as_list(statement["Action"]) == ["cloudwatch:PutMetricData"]
            assert "cloudwatch:namespace" in statement["Condition"]["StringEquals"]
    assert "kafka-cluster:WriteDataIdempotently" in statements(template, "TaskRole")["Cluster"]["Action"]


# ---------------------------------------------------------------- metrics and alarms


def lag_metric_name():
    test = PROJECT / "src/test/java/com/kotesh/orders/metrics/CloudWatchMetricsConfigTest.java"
    return re.search(r'LAG_METRIC = "([^"]+)"', test.read_text()).group(1)


def test_namespace_is_the_same_for_the_service_the_role_and_the_alarm(template, container, aws_profile):
    namespace = {"Fn::Sub": "spring-kafka-orders/${AWS::StackName}"}
    assert env(container)["ORDERS_METRICS_NAMESPACE"] == namespace
    condition = statements(template, "TaskRole")["PutOwnMetrics"]["Condition"]["StringEquals"]
    assert condition["cloudwatch:namespace"] == namespace
    lag = template["Resources"]["OutboxLagAlarm"]["Properties"]["Metrics"][0]["MetricStat"]["Metric"]
    assert lag["Namespace"] == namespace
    # ...and the aws profile reads the namespace from that variable.
    assert aws_profile["orders"]["cloudwatch"]["namespace"].startswith("${ORDERS_METRICS_NAMESPACE:")


def test_outbox_lag_alarm_matches_what_the_registry_publishes(template):
    props = template["Resources"]["OutboxLagAlarm"]["Properties"]
    raw, seconds = props["Metrics"]
    assert raw["MetricStat"]["Metric"]["MetricName"] == lag_metric_name()
    assert raw["MetricStat"]["Unit"] == "Milliseconds"  # asserted in CloudWatchMetricsConfigTest
    assert raw["MetricStat"]["Stat"] == "Maximum"
    assert raw["ReturnData"] is False
    assert seconds["Expression"] == f"{raw['Id']} / 1000" and seconds["ReturnData"] is True
    assert props["Threshold"] == {"Ref": "OutboxLagAlarmSeconds"}


def test_every_alarm_notifies_the_topic(template):
    for name, props in resources(template, "AWS::CloudWatch::Alarm").items():
        assert props["AlarmActions"] == [{"Ref": "AlarmTopic"}], name
        assert props["OKActions"] == [{"Ref": "AlarmTopic"}], name
    assert template["Resources"]["TasksAlarm"]["Properties"]["TreatMissingData"] == "breaching"


# ---------------------------------------------------------------- secrets


def test_credentials_only_arrive_as_secrets(container):
    for name in env(container):
        assert not re.search("PASSWORD|TOKEN|SECRET", name), name
    assert secrets(container)["ORDERS_ADMIN_TOKEN"] == {"Ref": "AdminTokenSecret"}
    assert set(secrets(container)) == {"DATABASE_USERNAME", "DATABASE_PASSWORD", "ORDERS_ADMIN_TOKEN"}


def test_generated_admin_token_passes_the_services_length_check(template):
    generated = template["Resources"]["AdminTokenSecret"]["Properties"]["GenerateSecretString"]
    assert generated["PasswordLength"] >= 16  # AdminTokenFilter refuses to start below 16
    assert generated["ExcludePunctuation"] is True  # safe to paste into a header


def test_execution_role_reads_only_the_two_secrets(template):
    (policy,) = template["Resources"]["TaskExecutionRole"]["Properties"]["Policies"]
    (statement,) = policy["PolicyDocument"]["Statement"]
    assert statement["Action"] == "secretsmanager:GetSecretValue"
    assert statement["Resource"] == [
        {"Fn::GetAtt": ["Database", "MasterUserSecret.SecretArn"]}, {"Ref": "AdminTokenSecret"}]


def test_database_is_encrypted_with_a_managed_password_and_kept_on_delete(template):
    database = template["Resources"]["Database"]
    assert database["DeletionPolicy"] == "Snapshot"
    props = database["Properties"]
    assert props["StorageEncrypted"] is True and props["ManageMasterUserPassword"] is True
    assert "MasterUserPassword" not in props


# ---------------------------------------------------------------- load balancer


def test_http_redirects_to_https_when_a_certificate_is_given(template):
    actions = template["Resources"]["HttpListener"]["Properties"]["DefaultActions"]["Fn::If"]
    assert actions[0] == "HasCertificate"
    assert actions[1][0]["RedirectConfig"]["Protocol"] == "HTTPS"
    assert actions[2][0]["Type"] == "forward"
    assert template["Resources"]["HttpsListener"]["Condition"] == "HasCertificate"


def test_target_group_checks_readiness_not_liveness(template, container):
    assert template["Resources"]["TargetGroup"]["Properties"]["HealthCheckPath"] == "/actuator/health/readiness"
    assert "liveness" in " ".join(container["HealthCheck"]["Command"])


def test_prometheus_endpoint_is_not_exposed_through_the_load_balancer(template):
    rule = template["Resources"]["HideMetricsRule"]["Properties"]
    # Attached to whichever listener forwards to the service.
    assert rule["ListenerArn"] == {"Fn::If": ["HasCertificate", {"Ref": "HttpsListener"}, {"Ref": "HttpListener"}]}
    (condition,) = rule["Conditions"]
    assert "/actuator/prometheus" in condition["PathPatternConfig"]["Values"]
    (action,) = rule["Actions"]
    assert action["Type"] == "fixed-response" and action["FixedResponseConfig"]["StatusCode"] == "404"


def test_admin_token_secret_name_is_prefixed_with_the_stack(template):
    assert template["Resources"]["AdminTokenSecret"]["Properties"]["Name"] == {"Fn::Sub": "${AWS::StackName}/admin-token"}
