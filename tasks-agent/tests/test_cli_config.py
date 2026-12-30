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
