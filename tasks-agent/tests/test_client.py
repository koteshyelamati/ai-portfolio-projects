from datetime import date

import httpx
import pytest

from tasks_agent.client import ApiUnavailable, Conflict, TaskNotFound, TasksApiError, TasksClient, ValidationFailed
from tasks_agent.models import Priority, Status, TaskRequest


def test_list_is_in_urgency_order(client):
    titles = [t.title for t in client.list_tasks()]
    # Earliest due first, undated last.
    assert titles == ["Archive old sprint", "Fix login bug", "Write release notes", "Upgrade Spring Boot"]


def test_priority_breaks_ties_on_the_same_due_date(backend, client):
    low = backend.add("Low", priority="LOW", due="2027-02-01")
    high = backend.add("High", priority="HIGH", due="2027-02-01")
    ids = [t.id for t in client.list_tasks() if t.dueDate == date(2027, 2, 1)]
    assert ids == [high, low]


def test_filters_by_status_and_overdue(client):
    assert [t.id for t in client.list_tasks(status=Status.IN_PROGRESS)] == [3]
    overdue = client.list_tasks(overdue=True)
    assert [t.id for t in overdue] == [1]
    assert overdue[0].overdue is True
    assert client.list_tasks(status=Status.DONE, overdue=True) == []


def test_create_applies_defaults_and_strips_title(client):
    task = client.create_task(TaskRequest(title="  Plan Q1  "))
    assert task.title == "Plan Q1"
    assert task.status is Status.TODO and task.priority is Priority.MEDIUM
    assert client.get_task(task.id).title == "Plan Q1"


def test_replace_overwrites_every_field(client):
    task = client.replace_task(2, TaskRequest(title="Release notes v2", priority=Priority.HIGH))
    assert task.title == "Release notes v2"
    assert task.dueDate is None  # PUT replaces, so an omitted due date is cleared


def test_set_status_and_delete(client):
    assert client.set_status(1, Status.DONE).status is Status.DONE
    client.delete_task(4)
    with pytest.raises(TaskNotFound) as err:
        client.get_task(4)
    assert err.value.task_id == 4 and err.value.status == 404


@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.set_status(99, Status.DONE),
        lambda c: c.replace_task(99, TaskRequest(title="x")),
        lambda c: c.delete_task(99),
    ],
)
def test_missing_task_is_task_not_found(client, call):
    with pytest.raises(TaskNotFound):
        call(client)


def test_validation_errors_carry_field_messages(client):
    # Bypass the pydantic model to send what a careless caller might.
    with pytest.raises(ValidationFailed) as err:
        client._send("POST", "/api/tasks", json={"title": "   "})
    assert err.value.errors == {"title": "must not be blank"}
    with pytest.raises(ValidationFailed) as err:
        client._send("POST", "/api/tasks", json={"title": "ok", "priority": "URGENT"})
    assert err.value.errors == {}  # unknown enum: rejected while reading, no field map


def test_conflict_and_other_errors_are_typed():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PATCH":
            return httpx.Response(409, json={"title": "Concurrent update", "detail": "reload"})
        return httpx.Response(503, text="down")

    with TasksClient("http://x", transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(Conflict):
            c.set_status(1, Status.DONE)
        with pytest.raises(TasksApiError) as err:
            c.list_tasks()
    assert err.value.status == 503


def test_network_failure_is_api_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with TasksClient("http://x", transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(ApiUnavailable) as err:
            c.list_tasks()
    assert "ConnectError" in err.value.detail
