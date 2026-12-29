"""Settings from the environment and wiring of client, tools, model and agent."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Mapping

from .agent import DEFAULT_MAX_STEPS, TasksAgent, build_model
from .client import TasksClient
from .fake_backend import FakeTasksBackend
from .tools import build_tools

DEMO_BOARD = Path(__file__).resolve().parent.parent / "evals" / "board.json"


@dataclass(frozen=True)
class Settings:
    api_url: str = "http://localhost:8080"
    llm: str = "offline"
    fake: bool = False  # use an in-memory demo board instead of the API
    max_steps: int = DEFAULT_MAX_STEPS

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        max_steps = int(env.get("TASKS_AGENT_MAX_STEPS", DEFAULT_MAX_STEPS))
        if not 1 <= max_steps <= 20:
            raise ValueError("TASKS_AGENT_MAX_STEPS must be between 1 and 20")
        return cls(
            api_url=env.get("TASKS_API_URL", cls.api_url),
            llm=env.get("TASKS_AGENT_LLM", cls.llm).lower(),
            fake=env.get("TASKS_AGENT_FAKE", "").lower() in {"1", "true", "yes"},
            max_steps=max_steps,
        )


def demo_backend(path: Path = DEMO_BOARD) -> FakeTasksBackend:
    """The eval board, with due dates kept as written and 'today' the real date."""
    return FakeTasksBackend.seeded(json.loads(path.read_text())["tasks"], today=date.today)


def build_client(settings: Settings) -> TasksClient:
    if settings.fake:
        return TasksClient("http://tasks.fake", transport=demo_backend().transport())
    return TasksClient(settings.api_url)


def build_agent(settings: Settings, client: TasksClient) -> TasksAgent:
    return TasksAgent(build_model(settings.llm), build_tools(client), max_steps=settings.max_steps)
