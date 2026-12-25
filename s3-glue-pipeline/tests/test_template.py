"""Static checks on deploy/template.yaml that cfn-lint can't know about."""

import importlib.util
import re
from pathlib import Path

import pyarrow as pa
import pytest
import yaml

from pipeline import storage
from pipeline.job import (
    DEFAULT_CURATED_PREFIX, DEFAULT_INDEX_PREFIX, DEFAULT_MANIFEST_PREFIX, DEFAULT_QUARANTINE_PREFIX,
)

ROOT = Path(__file__).resolve().parents[1]


class CfnLoader(yaml.SafeLoader):
    pass


def _tag(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    name = "Ref" if suffix == "Ref" else f"Fn::{suffix}"
    return {name: value}


CfnLoader.add_multi_constructor("!", _tag)


@pytest.fixture(scope="module")
def template():
    return yaml.load((ROOT / "deploy" / "template.yaml").read_text(), Loader=CfnLoader)


def resources(template, kind):
    return {name: r for name, r in template["Resources"].items() if r["Type"] == kind}


def test_buckets_are_private_encrypted_and_tls_only(template):
    buckets = resources(template, "AWS::S3::Bucket")
    assert set(buckets) == {"RawBucket", "CuratedBucket", "ArtifactsBucket"}
    for name, bucket in buckets.items():
        props = bucket["Properties"]
        assert all(props["PublicAccessBlockConfiguration"].values()), name
        rule = props["BucketEncryption"]["ServerSideEncryptionConfiguration"][0]
        assert rule["ServerSideEncryptionByDefault"]["SSEAlgorithm"] in ("AES256", "aws:kms"), name
    policies = {p["Properties"]["Bucket"]["Ref"]: p for p in resources(template, "AWS::S3::BucketPolicy").values()}
    assert set(policies) == set(buckets)
    for policy in policies.values():
        statement = policy["Properties"]["PolicyDocument"]["Statement"][0]
        assert statement["Effect"] == "Deny"
        assert statement["Condition"] == {"Bool": {"aws:SecureTransport": "false"}}


def _statements(template):
    role = template["Resources"]["GlueJobRole"]["Properties"]
    return [s for p in role["Policies"] for s in p["PolicyDocument"]["Statement"]]


def test_job_role_is_scoped_to_the_pipeline_prefixes(template):
    for statement in _statements(template):
        actions = statement["Action"] if isinstance(statement["Action"], list) else [statement["Action"]]
        assert not any(a in ("*", "s3:*") for a in actions), statement["Sid"]
        if any(a.startswith("s3:") for a in actions):
            assert statement["Resource"] != "*", statement["Sid"]
        if statement["Resource"] == "*":
            assert statement.get("Condition"), statement["Sid"]  # only metrics, limited by namespace
    by_sid = {s["Sid"]: s for s in _statements(template)}
    # Deletes only ever touch curated partitions, never raw data, quarantine or manifests.
    assert "s3:DeleteObject" in by_sid["WriteCurated"]["Action"]
    deleters = [s["Sid"] for s in _statements(template) if "s3:DeleteObject" in str(s["Action"])]
    assert deleters == ["WriteCurated"]


def test_role_prefixes_match_the_job_defaults(template):
    text = str(_statements(template))
    for prefix in (DEFAULT_CURATED_PREFIX, DEFAULT_QUARANTINE_PREFIX, DEFAULT_MANIFEST_PREFIX, DEFAULT_INDEX_PREFIX):
        assert f"/{prefix}/*" in text, prefix
    listed = next(s for s in _statements(template) if s["Sid"] == "ListCurated")["Condition"]["StringLike"]["s3:prefix"]
    assert f"{DEFAULT_INDEX_PREFIX}/*" in listed
    assert "RawPrefixTemplate" in str(template["Resources"]["CurateJob"])
    assert template["Parameters"]["RawPrefixTemplate"]["Default"].startswith("orders/")  # inside ReadRaw


def test_job_runs_one_at_a_time_with_the_entry_scripts_arguments(template):
    job = template["Resources"]["CurateJob"]["Properties"]
    assert job["Command"]["Name"] == "pythonshell" and job["Command"]["PythonVersion"] == "3.9"
    assert job["ExecutionProperty"]["MaxConcurrentRuns"] == 1
    spec = importlib.util.spec_from_file_location("orders_job", ROOT / "glue" / "orders_job.py")
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    args = {k[2:] for k in job["DefaultArguments"] if k.startswith("--") and not k.startswith("--extra")}
    args.discard("continuous-log-logGroup")
    assert set(entry.REQUIRED) <= args
    assert args <= set(entry.REQUIRED) | set(entry.OPTIONAL)


GLUE_TYPES = {
    pa.string(): "string",
    pa.timestamp("us", tz="UTC"): "timestamp",
    pa.decimal128(12, 2): "decimal(12,2)",
    pa.int32(): "int",
}


def test_catalog_table_matches_the_parquet_schema(template):
    table = template["Resources"]["OrdersTable"]["Properties"]["TableInput"]
    columns = [(c["Name"], c["Type"]) for c in table["StorageDescriptor"]["Columns"]]
    assert columns == [(f.name, GLUE_TYPES[f.type]) for f in storage.ORDER_SCHEMA]
    assert table["PartitionKeys"] == [{"Name": "dt", "Type": "string"}]


def test_partition_projection_matches_the_writer(template):
    params = template["Resources"]["OrdersTable"]["Properties"]["TableInput"]["Parameters"]
    location = params["storage.location.template"]["Fn::Sub"]
    from datetime import date

    written = storage.partition_prefix(DEFAULT_CURATED_PREFIX, date(2026, 12, 24))
    expected = re.sub(r"2026-12-24", "${!dt}", written)
    assert location == "s3://${CuratedBucket}/" + expected
    assert params["projection.dt.format"] == "yyyy-MM-dd"


def test_failures_reach_the_topic(template):
    rule = template["Resources"]["JobFailedRule"]["Properties"]
    assert rule["EventPattern"]["detail"]["jobName"] == {"Fn::If": [
        "HasSparkJob", [{"Ref": "CurateJob"}, {"Ref": "SparkCurateJob"}], [{"Ref": "CurateJob"}]]}
    assert "FAILED" in rule["EventPattern"]["detail"]["state"]
    assert rule["Targets"][0]["Arn"] == {"Ref": "FailureTopic"}


def test_checks_workgroup_keeps_results_private_and_short_lived(template):
    config = template["Resources"]["ChecksWorkGroup"]["Properties"]["WorkGroupConfiguration"]
    assert config["EnforceWorkGroupConfiguration"] is True
    results = config["ResultConfiguration"]
    assert results["OutputLocation"] == {"Fn::Sub": "s3://${ArtifactsBucket}/athena-results/"}
    assert results["EncryptionConfiguration"]["EncryptionOption"] in ("SSE_S3", "SSE_KMS")
    assert 0 < config["BytesScannedCutoffPerQuery"] <= 10 * 1024**3
    rules = template["Resources"]["ArtifactsBucket"]["Properties"]["LifecycleConfiguration"]["Rules"]
    assert any(r["Prefix"] == "athena-results/" and r["ExpirationInDays"] <= 30 for r in rules)
    # The job role never needs Athena; the check runs with the operator's credentials.
    assert "athena:" not in str(_statements(template))


def _role_statements(template, role):
    props = template["Resources"][role]["Properties"]
    return [s for p in props["Policies"] for s in p["PolicyDocument"]["Statement"]]


def test_spark_job_is_optional_and_scoped(template):
    for name in ("SparkJobRole", "SparkCurateJob"):
        assert template["Resources"][name]["Condition"] == "HasSparkJob"
    assert template["Parameters"]["EnableSparkJob"]["Default"] == "false"
    statements = _role_statements(template, "SparkJobRole")
    for statement in statements:
        actions = statement["Action"] if isinstance(statement["Action"], list) else [statement["Action"]]
        assert not any(a in ("*", "s3:*") for a in actions), statement["Sid"]
        if "s3:DeleteObject" in actions:
            resources = statement["Resource"] if isinstance(statement["Resource"], list) else [statement["Resource"]]
            for resource in resources:
                text = resource["Fn::Sub"]
                assert "RawBucket" not in text, statement["Sid"]  # never deletes raw data
    job = template["Resources"]["SparkCurateJob"]["Properties"]
    assert job["Command"]["Name"] == "glueetl" and job["GlueVersion"] == "5.0"
    assert job["ExecutionProperty"]["MaxConcurrentRuns"] == 1
    spec = importlib.util.spec_from_file_location("orders_spark_job", ROOT / "glue" / "orders_spark_job.py")
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    ours = {k[2:] for k in job["DefaultArguments"] if k[2:].islower() and "_" in k[2:]}
    assert set(entry.REQUIRED) <= ours <= set(entry.REQUIRED) | set(entry.OPTIONAL)
    assert "orders_spark_job.py" in job["Command"]["ScriptLocation"]["Fn::Sub"]
