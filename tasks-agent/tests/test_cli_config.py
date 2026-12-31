import io

import pytest

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver

from tasks_agent.cli import main
from tasks_agent.config import Settings, build_checkpointer, demo_backend


def test_settings_from_env():
    settings = Settings.from_env({"TASKS_API_URL": "http://api:8080", "TASKS_AGENT_LLM": "OpenAI",
                                  "TASKS_AGENT_FAKE": "1", "TASKS_AGENT_MAX_STEPS": "4"})
    assert settings == Settings(api_url="http://api:8080", llm="openai", fake=True, max_steps=4)
    assert Settings.from_env({}) == Settings()
    with pytest.raises(ValueError):
        Settings.from_env({"TASKS_AGENT_MAX_STEPS": "0"})


def test_confirmation_settings():
    assert Settings.from_env({}).confirm is True
    assert Settings.from_env({"TASKS_AGENT_CONFIRM": "off"}).confirm is False
    assert Settings.from_env({"TASKS_AGENT_CHECKPOINT_DB": "/tmp/t.sqlite"}).checkpoint_db == "/tmp/t.sqlite"
    assert Settings.from_env({"TASKS_AGENT_CHECKPOINT_DB": ""}).checkpoint_db is None


def test_build_checkpointer(tmp_path):
    assert isinstance(build_checkpointer(Settings()), InMemorySaver)
    saver = build_checkpointer(Settings(checkpoint_db=str(tmp_path / "threads.sqlite")))
    assert isinstance(saver, SqliteSaver)
    saver.conn.close()


def test_pause_ttl_and_dynamodb_settings():
    assert Settings.from_env({}).pause_ttl == 900
    assert Settings.from_env({"TASKS_AGENT_PAUSE_TTL": "60"}).pause_ttl == 60
    assert Settings.from_env({"TASKS_AGENT_PAUSE_TTL": "0"}).pause_ttl is None
    with pytest.raises(ValueError):
        Settings.from_env({"TASKS_AGENT_PAUSE_TTL": "-1"})
    assert Settings.from_env({"TASKS_AGENT_CHECKPOINT_TABLE": "t"}).checkpoint_table == "t"
    with pytest.raises(ValueError, match="not both"):
        Settings.from_env({"TASKS_AGENT_CHECKPOINT_TABLE": "t", "TASKS_AGENT_CHECKPOINT_DB": "x.sqlite"})
    assert Settings.from_env({"TASKS_AGENT_ORIGIN_SECRET": "s" * 32}).origin_secret == "s" * 32


def test_build_checkpointer_for_a_dynamodb_table(monkeypatch):
    from tasks_agent.dynamo_checkpoint import DynamoDBSaver

    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-west-1")
    saver = build_checkpointer(Settings(checkpoint_table="threads", pause_ttl=120))
    assert isinstance(saver, DynamoDBSaver)
    assert saver.table.name == "threads" and saver.ttl_seconds == 120
    assert build_checkpointer(Settings(checkpoint_table="threads", pause_ttl=None)).ttl_seconds == 900


def test_demo_board_matches_the_eval_board():
    assert [t["title"] for t in demo_backend().snapshot().values()][:2] == ["Fix login bug", "Write release notes"]


def test_cli_single_request_with_trace(monkeypatch):
    monkeypatch.delenv("TASKS_AGENT_LLM", raising=False)
    out = io.StringIO()
    assert main(["--fake", "--trace", "close", "the", "login", "bug"], out=out) == 0
    text = out.getvalue()
    assert '-> list_tasks({})' in text
    assert '-> move_task({"task_id": 1, "status": "DONE"})' in text
    assert text.rstrip().endswith("Closed #1 Fix login bug.")


def test_cli_prompt_loop_keeps_the_board_between_requests(monkeypatch):
    monkeypatch.delenv("TASKS_AGENT_LLM", raising=False)
    out = io.StringIO()
    main(["--fake"], stdin=io.StringIO("close task 1\nwhat is task 1?\n\n"), out=out)
    lines = out.getvalue().splitlines()
    assert lines[1] == "Closed #1 Fix login bug."
    assert lines[2].startswith("#1 Fix login bug (DONE")


@pytest.mark.parametrize(("answer", "reply"), [("y", "Deleted task #4."), ("", "Not confirmed, so I did not delete task 4.")])
def test_cli_asks_before_deleting(monkeypatch, answer, reply):
    monkeypatch.delenv("TASKS_AGENT_LLM", raising=False)
    out = io.StringIO()
    main(["--fake", "delete", "task", "4"], stdin=io.StringIO(answer + "\n"), out=out)
    text = out.getvalue()
    assert "Please confirm: delete task 4. Approve or reject?\n[y/N] " in text
    assert text.rstrip().endswith(reply)


def test_cli_prompt_loop_confirms_inline(monkeypatch):
    monkeypatch.delenv("TASKS_AGENT_LLM", raising=False)
    out = io.StringIO()
    main(["--fake"], stdin=io.StringIO("delete task 4\nyes\nwhat is task 4?\n\n"), out=out)
    assert "Deleted task #4." in out.getvalue()
    assert out.getvalue().rstrip().endswith("Task 4 does not exist.")


@pytest.fixture
def secrets(monkeypatch):
    import boto3
    from moto import mock_aws

    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-west-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with mock_aws():
        yield boto3.client("secretsmanager")


def test_openai_key_is_read_from_secrets_manager(secrets):
    from tasks_agent.config import load_openai_key

    plain = secrets.create_secret(Name="plain", SecretString="sk-plain\n")["ARN"]
    as_json = secrets.create_secret(Name="json", SecretString='{"OPENAI_API_KEY": "sk-json"}')["ARN"]
    env = {"OPENAI_API_KEY_SECRET_ARN": plain}
    assert load_openai_key(env) is True and env["OPENAI_API_KEY"] == "sk-plain"
    env = {"OPENAI_API_KEY_SECRET_ARN": as_json}
    assert load_openai_key(env) and env["OPENAI_API_KEY"] == "sk-json"


def test_openai_key_in_the_env_wins_and_no_arn_means_nothing_to_do(secrets):
    from tasks_agent.config import load_openai_key

    env = {"OPENAI_API_KEY_SECRET_ARN": "arn:never-read", "OPENAI_API_KEY": "sk-env"}
    assert load_openai_key(env) is False and env["OPENAI_API_KEY"] == "sk-env"
    assert load_openai_key({}) is False


def test_an_empty_secret_is_an_error(secrets):
    from tasks_agent.config import load_openai_key

    arn = secrets.create_secret(Name="empty", SecretString='{"other": "x"}')["ARN"]
    with pytest.raises(RuntimeError, match="no OpenAI API key"):
        load_openai_key({"OPENAI_API_KEY_SECRET_ARN": arn})
