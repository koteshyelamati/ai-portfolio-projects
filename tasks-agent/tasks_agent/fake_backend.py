"""In-memory stand-in for the springboot-angular-tasks API, served through httpx.MockTransport.

It copies the behaviour the agent depends on from ``TaskService`` / ``ApiExceptionHandler``:
urgency ordering (earliest due date first with undated last, then highest priority, then
oldest id), the ``overdue`` flag, the ``status`` / ``overdue`` filters, the request limits,
and RFC 7807 problem responses. Tests, evals and the ``--fake`` CLI mode all use it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Callable

import httpx

from .models import DESCRIPTION_MAX, TITLE_MAX, Priority, Status

PROBLEM = "application/problem+json"
_PRIORITY_RANK = {Priority.HIGH: 0, Priority.MEDIUM: 1, Priority.LOW: 2}
_ITEM = re.compile(r"^/api/tasks/(\d+)$")
_STATUS = re.compile(r"^/api/tasks/(\d+)/status$")


@dataclass
class StoredTask:
    id: int
    title: str
    description: str | None
    status: Status
    priority: Priority
    due_date: date | None
    created_at: datetime
    updated_at: datetime


@dataclass
class FakeTasksBackend:
    """A small task board. ``today`` drives the overdue flag, like the API's injected Clock."""

    today: Callable[[], date] = date.today
    tasks: dict[int, StoredTask] = field(default_factory=dict)
    requests: list[tuple[str, str]] = field(default_factory=list)
    _next_id: int = 1

    # ---- seeding / inspection -------------------------------------------------------

    def add(
        self,
        title: str,
        *,
        status: Status | str = Status.TODO,
        priority: Priority | str = Priority.MEDIUM,
        due: date | str | None = None,
        description: str | None = None,
    ) -> int:
        now = datetime.now(timezone.utc)
        task = StoredTask(
            id=self._next_id,
            title=title,
            description=description,
            status=Status(status),
            priority=Priority(priority),
            due_date=date.fromisoformat(due) if isinstance(due, str) else due,
            created_at=now,
            updated_at=now,
        )
        self.tasks[task.id] = task
        self._next_id += 1
        return task.id

    @classmethod
    def seeded(cls, tasks: list[dict[str, Any]], today: Callable[[], date] = date.today) -> "FakeTasksBackend":
        """A board from ``[{"title": ..., "status"?, "priority"?, "due"?, "description"?}]``."""
        backend = cls(today=today)
        for task in tasks:
            backend.add(task["title"], status=task.get("status", "TODO"), priority=task.get("priority", "MEDIUM"),
                        due=task.get("due"), description=task.get("description"))
        return backend

    def snapshot(self) -> dict[int, dict[str, Any]]:
        """The board as plain dicts keyed by id, for assertions on end state."""
        return {task_id: self._render(task) for task_id, task in sorted(self.tasks.items())}

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    # ---- HTTP -----------------------------------------------------------------------

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append((request.method, path))
        if path == "/api/tasks":
            if request.method == "GET":
                return self._list(request)
            if request.method == "POST":
                return self._create(request)
            return self._problem(405, "Method Not Allowed", f"{request.method} not supported", path)
        if match := _STATUS.match(path):
            if request.method != "PATCH":
                return self._problem(405, "Method Not Allowed", f"{request.method} not supported", path)
            return self._patch_status(int(match.group(1)), request)
        if match := _ITEM.match(path):
            task_id = int(match.group(1))
            if request.method == "GET":
                return self._with_task(task_id, path, lambda t: self._json(200, self._render(t)))
            if request.method == "PUT":
                return self._replace(task_id, request)
            if request.method == "DELETE":
                return self._delete(task_id, path)
            return self._problem(405, "Method Not Allowed", f"{request.method} not supported", path)
        return self._problem(404, "Not Found", f"No endpoint {request.method} {path}", path)

    def _list(self, request: httpx.Request) -> httpx.Response:
        raw_status = request.url.params.get("status")
        status = None
        if raw_status is not None:
            try:
                status = Status(raw_status)
            except ValueError:
                return self._problem(400, "Bad Request", f"Invalid status '{raw_status}'", "/api/tasks")
        overdue_only = request.url.params.get("overdue", "false").lower() == "true"
        tasks = list(self.tasks.values())
        if status is not None:
            tasks = [t for t in tasks if t.status == status]
        if overdue_only:
            tasks = [t for t in tasks if self._is_overdue(t)]
        tasks.sort(key=self._urgency)
        return self._json(200, [self._render(t) for t in tasks])

    def _create(self, request: httpx.Request) -> httpx.Response:
        body, error = self._validated_body(request, "/api/tasks")
        if error:
            return error
        task_id = self.add(
            body["title"],
            status=body["status"],
            priority=body["priority"],
            due=body["dueDate"],
            description=body["description"],
        )
        response = self._json(201, self._render(self.tasks[task_id]))
        response.headers["Location"] = f"/api/tasks/{task_id}"
        return response

    def _replace(self, task_id: int, request: httpx.Request) -> httpx.Response:
        path = f"/api/tasks/{task_id}"
        if task_id not in self.tasks:
            return self._not_found(task_id, path)
        body, error = self._validated_body(request, path)
        if error:
            return error
        task = self.tasks[task_id]
        task.title = body["title"]
        task.description = body["description"]
        task.status = Status(body["status"])
        task.priority = Priority(body["priority"])
        task.due_date = date.fromisoformat(body["dueDate"]) if body["dueDate"] else None
        task.updated_at = datetime.now(timezone.utc)
        return self._json(200, self._render(task))

    def _patch_status(self, task_id: int, request: httpx.Request) -> httpx.Response:
        path = f"/api/tasks/{task_id}/status"
        if task_id not in self.tasks:
            return self._not_found(task_id, path)
        data, error = self._read_json(request, path)
        if error:
            return error
        try:
            status = Status(data.get("status"))
        except ValueError:
            return self._invalid(path, {"status": "must not be null"})
        task = self.tasks[task_id]
        task.status = status
        task.updated_at = datetime.now(timezone.utc)
        return self._json(200, self._render(task))

    def _delete(self, task_id: int, path: str) -> httpx.Response:
        if task_id not in self.tasks:
            return self._not_found(task_id, path)
        del self.tasks[task_id]
        return httpx.Response(204)

    # ---- helpers --------------------------------------------------------------------

    def _with_task(self, task_id: int, path: str, render: Callable[[StoredTask], httpx.Response]):
        task = self.tasks.get(task_id)
        return render(task) if task else self._not_found(task_id, path)

    def _read_json(self, request: httpx.Request, path: str) -> tuple[dict[str, Any], httpx.Response | None]:
        try:
            data = json.loads(request.content or b"null")
        except ValueError:
            return {}, self._problem(400, "Bad Request", "Failed to read request", path)
        if not isinstance(data, dict):
            return {}, self._problem(400, "Bad Request", "Failed to read request", path)
        return data, None

    def _validated_body(self, request: httpx.Request, path: str):
        data, error = self._read_json(request, path)
        if error:
            return {}, error
        try:
            status = Status(data["status"]) if data.get("status") is not None else Status.TODO
            priority = Priority(data["priority"]) if data.get("priority") is not None else Priority.MEDIUM
            due = data.get("dueDate")
            if due is not None:
                date.fromisoformat(due)
        except (ValueError, TypeError):
            # Spring rejects unknown enums and bad dates while reading JSON, before validation.
            return {}, self._problem(400, "Bad Request", "Failed to read request", path)
        errors: dict[str, str] = {}
        title = data.get("title")
        if not isinstance(title, str) or not title.strip():
            errors["title"] = "must not be blank"
        elif len(title) > TITLE_MAX:
            errors["title"] = f"size must be between 0 and {TITLE_MAX}"
        description = data.get("description")
        if description is not None and len(str(description)) > DESCRIPTION_MAX:
            errors["description"] = f"size must be between 0 and {DESCRIPTION_MAX}"
        if errors:
            return {}, self._invalid(path, errors)
        body = {
            "title": title.strip(),
            "description": description,
            "status": status.value,
            "priority": priority.value,
            "dueDate": due,
        }
        return body, None

    def _is_overdue(self, task: StoredTask) -> bool:
        return task.due_date is not None and task.due_date < self.today() and task.status != Status.DONE

    def _urgency(self, task: StoredTask):
        return (task.due_date is None, task.due_date or date.max, _PRIORITY_RANK[task.priority], task.id)

    def _render(self, task: StoredTask) -> dict[str, Any]:
        return {
            "id": task.id,
            "title": task.title,
            "description": task.description,
            "status": task.status.value,
            "priority": task.priority.value,
            "dueDate": task.due_date.isoformat() if task.due_date else None,
            "overdue": self._is_overdue(task),
            "createdAt": task.created_at.isoformat(),
            "updatedAt": task.updated_at.isoformat(),
        }

    @staticmethod
    def _json(status: int, body: Any) -> httpx.Response:
        return httpx.Response(status, json=body)

    @staticmethod
    def _problem(status: int, title: str, detail: str, instance: str, **extra: Any) -> httpx.Response:
        body = {"type": "about:blank", "title": title, "status": status, "detail": detail, "instance": instance}
        body.update(extra)
        return httpx.Response(status, content=json.dumps(body), headers={"content-type": PROBLEM})

    def _not_found(self, task_id: int, path: str) -> httpx.Response:
        return self._problem(404, "Task not found", f"Task {task_id} not found", path, taskId=task_id)

    def _invalid(self, path: str, errors: dict[str, str]) -> httpx.Response:
        return self._problem(400, "Invalid request", "Request validation failed", path, errors=errors)
