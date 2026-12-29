"""FastAPI app: ``POST /chat`` runs one request through the agent and returns the trace.

    TASKS_AGENT_FAKE=1 uvicorn tasks_agent.api:app --reload      # in-memory demo board
    TASKS_API_URL=http://localhost:8080 uvicorn tasks_agent.api:app
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import FastAPI, Request
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from pydantic import BaseModel, Field

from .agent import TasksAgent
from .config import Settings, build_agent, build_client

MAX_MESSAGE = 2000
MAX_HISTORY = 20


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=MAX_MESSAGE * 4)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE)
    history: list[Turn] = Field(default_factory=list, max_length=MAX_HISTORY)


class ToolCallOut(BaseModel):
    name: str
    args: dict[str, Any]
    result: Any


class ChatResponse(BaseModel):
    reply: str
    tool_calls: list[ToolCallOut]
    stopped: bool


def _history(turns: list[Turn]) -> list[BaseMessage]:
    return [HumanMessage(t.content) if t.role == "user" else AIMessage(t.content) for t in turns]


def create_app(settings: Settings | None = None, agent: TasksAgent | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        client = None
        if agent is None:
            resolved = settings or Settings.from_env()
            client = build_client(resolved)
            app.state.agent = build_agent(resolved, client)
        else:
            app.state.agent = agent
        yield
        if client is not None:
            client.close()

    app = FastAPI(title="tasks-agent", version="0.1.0", lifespan=lifespan)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    # A plain def: FastAPI runs it in a worker thread, so the blocking HTTP calls are fine.
    @app.post("/chat", response_model=ChatResponse)
    def chat(body: ChatRequest, request: Request) -> ChatResponse:
        result = request.app.state.agent.run(body.message.strip(), _history(body.history))
        return ChatResponse(
            reply=result.reply,
            tool_calls=[ToolCallOut(**c.as_dict()) for c in result.tool_calls],
            stopped=result.stopped,
        )

    return app


app = create_app()
