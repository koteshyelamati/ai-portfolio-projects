"""Typed HTTP client for the springboot-angular-tasks REST API.

The API answers errors with RFC 7807 ``application/problem+json``; those become
typed exceptions so callers (the agent's tools) can tell the model what went wrong.
"""

from __future__ import annotations

from typing import Any

import httpx

from .models import Status, Task, TaskRequest


class TasksApiError(Exception):
    """Any non-2xx answer from the API, or the API being unreachable."""

    def __init__(self, status: int, title: str, detail: str = "", errors: dict[str, str] | None = None):
        self.status = status
        self.title = title
        self.detail = detail
        self.errors = dict(errors or {})
        super().__init__(f"{status} {title}: {detail}" if detail else f"{status} {title}")


class TaskNotFound(TasksApiError):
    def __init__(self, task_id: int, detail: str = ""):
        self.task_id = task_id
        super().__init__(404, "Task not found", detail or f"Task {task_id} not found")


class ValidationFailed(TasksApiError):
    pass


class Conflict(TasksApiError):
    pass


class ApiUnavailable(TasksApiError):
    def __init__(self, detail: str):
        super().__init__(0, "Tasks API unavailable", detail)


def _problem(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _raise_for(response: httpx.Response, task_id: int | None = None) -> None:
    if response.is_success:
        return
    problem = _problem(response)
    title = str(problem.get("title") or response.reason_phrase or "Error")
    detail = str(problem.get("detail") or "")
    if response.status_code == 404 and task_id is not None:
        raise TaskNotFound(int(problem.get("taskId", task_id)), detail)
    if response.status_code == 400:
        errors = problem.get("errors") if isinstance(problem.get("errors"), dict) else {}
        raise ValidationFailed(400, title, detail, {str(k): str(v) for k, v in errors.items()})
    if response.status_code == 409:
        raise Conflict(409, title, detail)
    raise TasksApiError(response.status_code, title, detail)


class TasksClient:
    """Thin wrapper over ``/api/tasks``. Pass ``transport`` to use the in-memory fake."""

    def __init__(
        self,
        base_url: str = "http://localhost:8080",
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 10.0,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"), transport=transport, timeout=timeout, headers=headers
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "TasksClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _send(self, method: str, path: str, task_id: int | None = None, **kwargs: Any) -> httpx.Response:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise ApiUnavailable(f"{type(exc).__name__}: {exc}") from exc
        _raise_for(response, task_id)
        return response

    def list_tasks(self, status: Status | None = None, overdue: bool | None = None) -> list[Task]:
        params: dict[str, str] = {}
        if status is not None:
            params["status"] = Status(status).value
        if overdue:
            params["overdue"] = "true"
        response = self._send("GET", "/api/tasks", params=params)
        return [Task.model_validate(item) for item in response.json()]

    def get_task(self, task_id: int) -> Task:
        return Task.model_validate(self._send("GET", f"/api/tasks/{task_id}", task_id).json())

    def create_task(self, request: TaskRequest) -> Task:
        body = request.model_dump(mode="json")
        return Task.model_validate(self._send("POST", "/api/tasks", json=body).json())

    def replace_task(self, task_id: int, request: TaskRequest) -> Task:
        body = request.model_dump(mode="json")
        return Task.model_validate(self._send("PUT", f"/api/tasks/{task_id}", task_id, json=body).json())

    def set_status(self, task_id: int, status: Status) -> Task:
        body = {"status": Status(status).value}
        return Task.model_validate(
            self._send("PATCH", f"/api/tasks/{task_id}/status", task_id, json=body).json()
        )

    def delete_task(self, task_id: int) -> None:
        self._send("DELETE", f"/api/tasks/{task_id}", task_id)
