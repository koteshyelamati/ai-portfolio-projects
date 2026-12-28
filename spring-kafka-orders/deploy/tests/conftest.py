from pathlib import Path

import pytest
import yaml

DEPLOY = Path(__file__).resolve().parents[1]
PROJECT = DEPLOY.parent


class CfnLoader(yaml.SafeLoader):
    """Reads CloudFormation short-form tags (!Ref, !Sub, ...) as their long form."""


def _tag(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    if suffix == "GetAtt" and isinstance(value, str):
        value = value.split(".", 1)
    return {"Ref" if suffix == "Ref" else f"Fn::{suffix}": value}


CfnLoader.add_multi_constructor("!", _tag)


def load(path):
    return yaml.load(Path(path).read_text(), Loader=CfnLoader)


@pytest.fixture(scope="session")
def template():
    return load(DEPLOY / "template.yaml")


@pytest.fixture(scope="session")
def app_config():
    return yaml.safe_load((PROJECT / "src/main/resources/application.yml").read_text())


@pytest.fixture(scope="session")
def aws_profile():
    return yaml.safe_load((PROJECT / "src/main/resources/application-aws.yml").read_text())
