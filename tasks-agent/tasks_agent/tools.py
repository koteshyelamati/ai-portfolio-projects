"""LangChain tools over the tasks API.

Each tool returns a short JSON string. API errors are returned as ``{"error": ...}``
results rather than raised, so the model sees what went wrong (a missing id, a title
that is too long) and can correct itself or tell the user.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Callable

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field, ValidationError

from .client import TaskNotFound, TasksApiError, TasksClient, ValidationFailed
from .models import DESCRIPTION_MAX, TITLE_MAX, Priority, Status, Task, TaskRequest

DESTRUCTIVE_TOOLS = frozenset({"delete_task"})


def task_summary(task: Task) -> dict[str, Any]:
    """What the model needs about a task; timestamps are left out to save tokens."""
    summary: dict[str, Any] = {
        "id": task.id,
        "title": task.title,
        "status": task.status.value,
        "priority": task.priority.value,
    }
    if task.dueDate:
        summary["dueDate"] = task.dueDate.isoformat()
    if task.overdue:
        summary["overdue"] = True
    if task.description:
        summary["description"] = task.description
    return summary


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _error(exc: Exception) -> str:
    if isinstance(exc, TaskNotFound):
        return _dump({"error": "not_found", "message": f"Task {exc.task_id} does not exist"})
    if isinstance(exc, ValidationFailed):
        body: dict[str, Any] = {"error": "invalid", "message": exc.detail or exc.title}
        if exc.errors:
            body["fields"] = exc.errors
        return _dump(body)
    if isinstance(exc, ValidationError):
        fields = {".".join(str(p) for p in e["loc"]) or "request": e["msg"] for e in exc.errors()}
        return _dump({"error": "invalid", "message": "Request validation failed", "fields": fields})
    if isinstance(exc, TasksApiError):
        return _dump({"error": "api_error", "status": exc.status, "message": str(exc)})
    raise exc


def _safe(fn: Callable[..., Any]) -> Callable[..., str]:
    def run(**kwargs: Any) -> str:
        try:
            return _dump(fn(**kwargs))
        except (TasksApiError, ValidationError) as exc:
            return _error(exc)

    run.__name__ = fn.__name__
    run.__doc__ = fn.__doc__
    return run


class ListTasksArgs(BaseModel):
    status: Status | None = Field(default=None, description="Only tasks in this column")
    overdue: bool = Field(default=False, description="Only tasks past their due date and not done")


class TaskIdArgs(BaseModel):
    task_id: int = Field(description="The task's numeric id")


class CreateTaskArgs(BaseModel):
    title: str = Field(description=f"Short title, at most {TITLE_MAX} characters")
    description: str | None = Field(default=None, description=f"Details, at most {DESCRIPTION_MAX} characters")
    priority: Priority = Field(default=Priority.MEDIUM)
    due_date: date | None = Field(default=None, description="ISO date, e.g. 2027-01-08")
    status: Status = Field(default=Status.TODO, description="Column to create it in")


class UpdateTaskArgs(BaseModel):
    task_id: int = Field(description="The task's numeric id")
    title: str | None = Field(default=None, description="New title; omit to keep")
    description: str | None = Field(default=None, description="New description; omit to keep")
    priority: Priority | None = Field(default=None, description="New priority; omit to keep")
    due_date: date | None = Field(default=None, description="New ISO due date; omit to keep")
    clear_due_date: bool = Field(default=False, description="Remove the due date")


class MoveTaskArgs(BaseModel):
    task_id: int = Field(description="The task's numeric id")
    status: Status = Field(description="TODO, IN_PROGRESS or DONE. DONE closes the task.")


def build_tools(client: TasksClient) -> list[BaseTool]:
    def list_tasks(status: Status | None = None, overdue: bool = False) -> dict[str, Any]:
        tasks = client.list_tasks(status=status, overdue=overdue)
        return {"count": len(tasks), "tasks": [task_summary(t) for t in tasks]}

    def get_task(task_id: int) -> dict[str, Any]:
        return task_summary(client.get_task(task_id))

    def create_task(
        title: str,
        description: str | None = None,
        priority: Priority = Priority.MEDIUM,
        due_date: date | None = None,
        status: Status = Status.TODO,
    ) -> dict[str, Any]:
        request = TaskRequest(
            title=title.strip(), description=description, priority=priority, dueDate=due_date, status=status
        )
        return {"created": task_summary(client.create_task(request))}

    def update_task(
        task_id: int,
        title: str | None = None,
        description: str | None = None,
        priority: Priority | None = None,
        due_date: date | None = None,
        clear_due_date: bool = False,
    ) -> dict[str, Any]:
        # PUT replaces every field, so read the task and send it back with the changes.
        current = client.get_task(task_id).to_request()
        changes: dict[str, Any] = {}
        if title is not None:
            changes["title"] = title.strip()
        if description is not None:
            changes["description"] = description
        if priority is not None:
            changes["priority"] = priority
        if clear_due_date:
            changes["dueDate"] = None
        elif due_date is not None:
            changes["dueDate"] = due_date
        if not changes:
            return {"error": "invalid", "message": "Nothing to change"}
        merged = TaskRequest.model_validate({**current.model_dump(), **changes})
        return {"updated": task_summary(client.replace_task(task_id, merged))}

    def move_task(task_id: int, status: Status) -> dict[str, Any]:
        return {"moved": task_summary(client.set_status(task_id, status))}

    def delete_task(task_id: int) -> dict[str, Any]:
        client.delete_task(task_id)
        return {"deleted": task_id}

    specs = [
        (list_tasks, ListTasksArgs, "List tasks in urgency order (earliest due first, then priority)."),
        (get_task, TaskIdArgs, "Get one task by id."),
        (create_task, CreateTaskArgs, "Create a task."),
        (
            update_task,
            UpdateTaskArgs,
            "Change a task's title, description, priority or due date. Use move_task for status.",
        ),
        (move_task, MoveTaskArgs, "Move a task to another column: start (IN_PROGRESS), close (DONE), reopen (TODO)."),
        (delete_task, TaskIdArgs, "Delete a task permanently. Prefer move_task to DONE unless asked to delete."),
    ]
    return [
        StructuredTool.from_function(func=_safe(fn), name=fn.__name__, description=desc, args_schema=schema)
        for fn, schema, desc in specs
    ]
