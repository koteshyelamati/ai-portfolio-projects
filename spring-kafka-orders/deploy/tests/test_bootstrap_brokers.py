"""The custom resource handler, run against fake boto3 and cfnresponse modules."""

import importlib.util
import sys
import types

import pytest

from .conftest import DEPLOY

ARN = "arn:aws:kafka:eu-west-1:123456789012:cluster/orders-kafka/1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d-s1"
BROKERS = "boot-abc.c1.kafka-serverless.eu-west-1.amazonaws.com:9098"


class FakeKafka:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    def get_bootstrap_brokers(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


@pytest.fixture
def run(monkeypatch):
    sent = []
    cfnresponse = types.SimpleNamespace(
        SUCCESS="SUCCESS", FAILED="FAILED",
        send=lambda event, context, status, data, physical_id=None, noEcho=False, reason=None:
            sent.append({"status": status, "data": data, "id": physical_id, "reason": reason}))
    kafka = FakeKafka(response={"BootstrapBrokerStringSaslIam": BROKERS})
    boto3 = types.SimpleNamespace(client=lambda name: kafka if name == "kafka" else pytest.fail(name))
    monkeypatch.setitem(sys.modules, "cfnresponse", cfnresponse)
    monkeypatch.setitem(sys.modules, "boto3", boto3)
    spec = importlib.util.spec_from_file_location("bootstrap_brokers", DEPLOY / "bootstrap_brokers.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def invoke(request_type, **event):
        module.handler({"RequestType": request_type, "ResourceProperties": {"ClusterArn": ARN}, **event}, None)
        (response,) = sent
        return response

    invoke.kafka = kafka
    return invoke


@pytest.mark.parametrize("request_type", ["Create", "Update"])
def test_returns_the_iam_brokers(run, request_type):
    response = run(request_type)
    assert response == {"status": "SUCCESS", "data": {"Brokers": BROKERS}, "id": ARN, "reason": None}
    assert run.kafka.calls == [{"ClusterArn": ARN}]


def test_delete_succeeds_without_calling_kafka(run):
    response = run("Delete", PhysicalResourceId=ARN)
    assert response["status"] == "SUCCESS" and response["id"] == ARN
    assert run.kafka.calls == []


def test_cluster_without_iam_brokers_fails_the_resource(run):
    run.kafka.response = {"BootstrapBrokerStringTls": "b-1:9094"}
    response = run("Create")
    assert response["status"] == "FAILED"
    assert "IAM" in response["reason"]


def test_api_errors_are_reported_not_left_to_time_out(run):
    run.kafka.error = RuntimeError("AccessDenied " + "x" * 1000)
    response = run("Create")
    assert response["status"] == "FAILED" and response["id"] == "bootstrap-brokers"
    assert response["reason"].startswith("AccessDenied") and len(response["reason"]) == 500


def test_inline_code_in_the_template_is_this_file(template):
    inline = template["Resources"]["BootstrapBrokersFunction"]["Properties"]["Code"]["ZipFile"]
    assert inline == (DEPLOY / "bootstrap_brokers.py").read_text()


def test_function_may_only_read_this_clusters_brokers(template):
    (policy,) = template["Resources"]["BootstrapBrokersFunctionRole"]["Properties"]["Policies"]
    (statement,) = policy["PolicyDocument"]["Statement"]
    assert statement["Action"] == "kafka:GetBootstrapBrokers"
    assert statement["Resource"] == {"Ref": "KafkaCluster"}
