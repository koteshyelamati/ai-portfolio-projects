"""Types mirroring the springboot-angular-tasks API DTOs."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

TITLE_MAX = 120
DESCRIPTION_MAX = 2000


class Status(str, Enum):
    TODO = "TODO"
    IN_PROGRESS = "IN_PROGRESS"
    DONE = "DONE"


class Priority(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class TaskRequest(BaseModel):
    """Body for POST /api/tasks and PUT /api/tasks/{id} (PUT replaces every field)."""

    title: str = Field(min_length=1, max_length=TITLE_MAX)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX)
    status: Status = Status.TODO
    priority: Priority = Priority.MEDIUM
    dueDate: date | None = None


class Task(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    title: str
    description: str | None = None
    status: Status
    priority: Priority
    dueDate: date | None = None
    overdue: bool = False
    createdAt: datetime | None = None
    updatedAt: datetime | None = None

    def to_request(self) -> TaskRequest:
        return TaskRequest(
            title=self.title,
            description=self.description,
            status=self.status,
            priority=self.priority,
            dueDate=self.dueDate,
        )
