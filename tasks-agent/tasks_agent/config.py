"""Settings from the environment and wiring of client, tools, model and agent."""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Mapping

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver

from .agent import DEFAULT_MAX_STEPS, DEFAULT_PAUSE_TTL, TasksAgent, build_model
from .client import TasksClient
from .fake_backend import FakeTasksBackend
from .tools import DESTRUCTIVE_TOOLS, build_tools

_FALSE = {"0", "false", "no", "off"}

DEMO_BOARD = Path(__file__).resolve().parent.parent / "evals" / "board.json"


@dataclass(frozen=True)
class Settings:
    api_url: str = "http://localhost:8080"
    llm: str = "offline"
    fake: bool = False  # use an in-memory demo board instead of the API
    max_steps: int = DEFAULT_MAX_STEPS
    confirm: bool = True  # pause before destructive tools until the user approves
    checkpoint_db: str | None = None  # SQLite file for paused threads; in memory when unset
    checkpoint_table: str | None = None  # DynamoDB table for paused threads (Lambda)
    pause_ttl: int | None = DEFAULT_PAUSE_TTL  # seconds a paused delete waits; None = forever
    origin_secret: str | None = None  # when set, requests need a matching X-Origin-Verify header

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        max_steps = int(env.get("TASKS_AGENT_MAX_STEPS", DEFAULT_MAX_STEPS))
        if not 1 <= max_steps <= 20:
            raise ValueError("TASKS_AGENT_MAX_STEPS must be between 1 and 20")
        pause_ttl: int | None = int(env.get("TASKS_AGENT_PAUSE_TTL", DEFAULT_PAUSE_TTL))
        if pause_ttl is not None and pause_ttl < 0:
            raise ValueError("TASKS_AGENT_PAUSE_TTL must be 0 (never expire) or more seconds")
        if pause_ttl == 0:
            pause_ttl = None
        db, table = env.get("TASKS_AGENT_CHECKPOINT_DB") or None, env.get("TASKS_AGENT_CHECKPOINT_TABLE") or None
        if db and table:
            raise ValueError("Set TASKS_AGENT_CHECKPOINT_DB or TASKS_AGENT_CHECKPOINT_TABLE, not both")
        return cls(
            api_url=env.get("TASKS_API_URL", cls.api_url),
            llm=env.get("TASKS_AGENT_LLM", cls.llm).lower(),
            fake=env.get("TASKS_AGENT_FAKE", "").lower() in {"1", "true", "yes"},
            max_steps=max_steps,
            confirm=env.get("TASKS_AGENT_CONFIRM", "1").lower() not in _FALSE,
            checkpoint_db=db,
            checkpoint_table=table,
            pause_ttl=pause_ttl,
            origin_secret=env.get("TASKS_AGENT_ORIGIN_SECRET") or None,
        )


def demo_backend(path: Path = DEMO_BOARD) -> FakeTasksBackend:
    """The eval board, with due dates kept as written and 'today' the real date."""
    return FakeTasksBackend.seeded(json.loads(path.read_text())["tasks"], today=date.today)


def build_client(settings: Settings) -> TasksClient:
    if settings.fake:
        return TasksClient("http://tasks.fake", transport=demo_backend().transport())
    return TasksClient(settings.api_url)


def build_checkpointer(settings: Settings) -> BaseCheckpointSaver:
    """Where paused threads live. SQLite keeps them across restarts of the API; DynamoDB
    shares them between Lambda instances and lets the table's TTL remove abandoned ones."""
    if settings.checkpoint_table is not None:
        from .dynamo_checkpoint import DEFAULT_TTL, DynamoDBSaver

        return DynamoDBSaver.from_table_name(settings.checkpoint_table, ttl_seconds=settings.pause_ttl or DEFAULT_TTL)
    if settings.checkpoint_db is None:
        return InMemorySaver()
    conn = sqlite3.connect(settings.checkpoint_db, check_same_thread=False)
    return SqliteSaver(conn)


def load_openai_key(env: dict[str, str] | None = None) -> bool:
    """On Lambda the OpenAI key lives in Secrets Manager, not in the function's environment:
    when ``OPENAI_API_KEY_SECRET_ARN`` is set and ``OPENAI_API_KEY`` is not, read the secret
    (a plain string, or JSON with an ``OPENAI_API_KEY`` or ``api_key`` field) into the env."""
    env = os.environ if env is None else env
    arn = env.get("OPENAI_API_KEY_SECRET_ARN")
    if not arn or env.get("OPENAI_API_KEY"):
        return False
    import boto3

    value = boto3.client("secretsmanager").get_secret_value(SecretId=arn)["SecretString"].strip()
    if value.startswith("{"):
        data = json.loads(value)
        value = data.get("OPENAI_API_KEY") or data.get("api_key") or ""
    if not value:
        raise RuntimeError(f"Secret {arn} has no OpenAI API key")
    env["OPENAI_API_KEY"] = value
    return True


def build_agent(
    settings: Settings, client: TasksClient, checkpointer: BaseCheckpointSaver | None = None
) -> TasksAgent:
    if settings.llm == "openai":
        load_openai_key()
    return TasksAgent(
        build_model(settings.llm),
        build_tools(client),
        max_steps=settings.max_steps,
        confirm=DESTRUCTIVE_TOOLS if settings.confirm else frozenset(),
        checkpointer=checkpointer or build_checkpointer(settings),
        pause_ttl=settings.pause_ttl,
    )
