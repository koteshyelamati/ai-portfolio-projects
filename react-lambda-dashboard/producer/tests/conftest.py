import pytest
from botocore.credentials import Credentials

ENDPOINT = "https://abc123.execute-api.eu-west-1.amazonaws.com/prod"


@pytest.fixture
def creds():
    return Credentials("AKIDEXAMPLE", "secret", "session-token")
