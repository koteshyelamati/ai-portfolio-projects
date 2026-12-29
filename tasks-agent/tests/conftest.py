from datetime import date

import pytest

from tasks_agent.client import TasksClient
from tasks_agent.fake_backend import FakeTasksBackend

TODAY = date(2026, 12, 29)  # a Tuesday


@pytest.fixture
def backend() -> FakeTasksBackend:
    board = FakeTasksBackend(today=lambda: TODAY)
    board.add("Fix login bug", priority="HIGH", due="2026-12-28")  # 1, overdue
    board.add("Write release notes", due="2027-01-04")  # 2
    board.add("Upgrade Spring Boot", status="IN_PROGRESS", priority="LOW")  # 3
    board.add("Archive old sprint", status="DONE", due="2026-12-01")  # 4, done so not overdue
    return board


@pytest.fixture
def client(backend: FakeTasksBackend) -> TasksClient:
    with TasksClient("http://tasks.test", transport=backend.transport()) as c:
        yield c
