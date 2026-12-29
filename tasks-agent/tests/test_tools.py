import json

import pytest

from tasks_agent.tools import DESTRUCTIVE_TOOLS, build_tools


@pytest.fixture
def tools(client):
    return {tool.name: tool for tool in build_tools(client)}


def call(tools, name, **args):
    return json.loads(tools[name].invoke(args))


def test_tool_names_and_schemas(tools):
    assert set(tools) == {"list_tasks", "get_task", "create_task", "update_task", "move_task", "delete_task"}
    assert DESTRUCTIVE_TOOLS <= set(tools)
    move = tools["move_task"].args
    assert move["status"]["$ref"].endswith("Status") or "enum" in json.dumps(move["status"])
    assert set(tools["create_task"].args) == {"title", "description", "priority", "due_date", "status"}


def test_list_tasks_is_compact(tools):
    result = call(tools, "list_tasks", overdue=True)
    assert result == {
        "count": 1,
        "tasks": [{"id": 1, "title": "Fix login bug", "status": "TODO", "priority": "HIGH",
                   "dueDate": "2026-12-28", "overdue": True}],
    }


def test_list_by_status_accepts_strings(tools):
    assert [t["id"] for t in call(tools, "list_tasks", status="IN_PROGRESS")["tasks"]] == [3]


def test_create_task(tools, backend):
    result = call(tools, "create_task", title="Book venue", priority="HIGH", due_date="2027-01-08")
    created = result["created"]
    assert created["title"] == "Book venue" and created["dueDate"] == "2027-01-08"
    assert backend.snapshot()[created["id"]]["priority"] == "HIGH"


def test_create_task_too_long_title_is_an_error_result(tools, backend):
    result = call(tools, "create_task", title="x" * 121)
    assert result["error"] == "invalid" and "title" in result["fields"]
    assert len(backend.tasks) == 4


def test_update_task_keeps_unchanged_fields(tools, backend):
    result = call(tools, "update_task", task_id=1, priority="LOW")
    assert result["updated"]["priority"] == "LOW"
    stored = backend.snapshot()[1]
    assert stored["title"] == "Fix login bug" and stored["dueDate"] == "2026-12-28"
    assert ("PUT", "/api/tasks/1") in backend.requests


def test_update_task_can_clear_the_due_date(tools, backend):
    call(tools, "update_task", task_id=2, clear_due_date=True)
    assert backend.snapshot()[2]["dueDate"] is None


def test_update_without_changes_does_not_write(tools, backend):
    assert call(tools, "update_task", task_id=2)["error"] == "invalid"
    assert ("PUT", "/api/tasks/2") not in backend.requests


def test_move_and_delete(tools, backend):
    assert call(tools, "move_task", task_id=1, status="DONE")["moved"]["status"] == "DONE"
    assert call(tools, "delete_task", task_id=4) == {"deleted": 4}
    assert 4 not in backend.tasks


def test_missing_task_is_reported_not_raised(tools):
    assert call(tools, "move_task", task_id=42, status="DONE") == {
        "error": "not_found", "message": "Task 42 does not exist"}
    assert call(tools, "get_task", task_id=42)["error"] == "not_found"
