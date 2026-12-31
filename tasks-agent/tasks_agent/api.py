"""FastAPI app: ``POST /chat`` runs one request through the agent and returns the trace.

    TASKS_AGENT_FAKE=1 uvicorn tasks_agent.api:app --reload      # in-memory demo board
    TASKS_API_URL=http://localhost:8080 uvicorn tasks_agent.api:app
"""

from __future__ import annotations

import hmac
from contextlib import asynccontextmanager
from typing import Any, Iterator, Literal

from fastapi import FastAPI, HTTPException, Path, Request
from fastapi.responses import JSONResponse, StreamingResponse
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from pydantic import BaseModel, Field

from .agent import AgentResult, NothingPending, TasksAgent
from .config import Settings, build_agent, build_checkpointer, build_client
from .streaming import sse

MAX_MESSAGE = 2000
MAX_HISTORY = 20
ORIGIN_HEADER = "X-Origin-Verify"
OPEN_PATHS = frozenset({"/healthz"})  # the Lambda Web Adapter's readiness check has no header


NOT_PENDING = "Nothing is waiting for confirmation in this thread"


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


class PendingOut(BaseModel):
    id: str
    name: str
    args: dict[str, Any]


class ChatResponse(BaseModel):
    reply: str
    tool_calls: list[ToolCallOut]
    stopped: bool
    thread_id: str | None = None
    pending: list[PendingOut] = Field(default_factory=list)  # approve or reject via /chat/{thread_id}/confirm


class ConfirmRequest(BaseModel):
    approved: bool


def _response(result: AgentResult) -> ChatResponse:
    return ChatResponse(
        reply=result.reply,
        tool_calls=[ToolCallOut(**c.as_dict()) for c in result.tool_calls],
        stopped=result.stopped,
        thread_id=result.thread_id,
        pending=[PendingOut(**p.as_dict()) for p in result.pending],
    )


def _history(turns: list[Turn]) -> list[BaseMessage]:
    return [HumanMessage(t.content) if t.role == "user" else AIMessage(t.content) for t in turns]


def _event_stream(events: Iterator[tuple[str, dict[str, Any]]]) -> StreamingResponse:
    def body_iter():
        try:
            for name, data in events:
                yield sse(name, data)
        except Exception:  # the status line is already sent, so report it as an event
            yield sse("error", {"message": "The agent failed while answering; please try again."})
            raise

    # A sync iterator: Starlette runs it in a worker thread, like the plain-def routes.
    return StreamingResponse(
        body_iter(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


ThreadId = Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


def create_app(settings: Settings | None = None, agent: TasksAgent | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        client = checkpointer = None
        if agent is None:
            resolved = settings or Settings.from_env()
            client = build_client(resolved)
            checkpointer = build_checkpointer(resolved)
            app.state.agent = build_agent(resolved, client, checkpointer)
        else:
            app.state.agent = agent
        yield
        if client is not None:
            client.close()
        if conn := getattr(checkpointer, "conn", None):
            conn.close()

    app = FastAPI(title="tasks-agent", version="0.1.0", lifespan=lifespan)
    secret = (settings or Settings.from_env()).origin_secret

    if secret:
        expected = secret.encode()

        @app.middleware("http")
        async def require_origin_header(request: Request, call_next):
            """Behind CloudFront the function URL is public; only CloudFront knows the secret."""
            given = request.headers.get(ORIGIN_HEADER, "").encode()
            if request.url.path not in OPEN_PATHS and not hmac.compare_digest(given, expected):
                return JSONResponse({"detail": "Forbidden"}, status_code=403)
            return await call_next(request)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    # A plain def: FastAPI runs it in a worker thread, so the blocking HTTP calls are fine.
    @app.post("/chat", response_model=ChatResponse)
    def chat(body: ChatRequest, request: Request) -> ChatResponse:
        return _response(request.app.state.agent.run(body.message.strip(), _history(body.history)))

    @app.post("/chat/stream")
    def chat_stream(body: ChatRequest, request: Request) -> StreamingResponse:
        """Server-sent events: token, tool_call, tool_result, then done or confirm_required."""
        return _event_stream(request.app.state.agent.stream(body.message.strip(), _history(body.history)))

    @app.post("/chat/{thread_id}/confirm", response_model=ChatResponse)
    def confirm(body: ConfirmRequest, request: Request, thread_id: str = ThreadId) -> ChatResponse:
        try:
            return _response(request.app.state.agent.resume(thread_id, body.approved))
        except NothingPending:
            raise HTTPException(status_code=404, detail=NOT_PENDING)

    @app.post("/chat/{thread_id}/confirm/stream")
    def confirm_stream(body: ConfirmRequest, request: Request, thread_id: str = ThreadId) -> StreamingResponse:
        """The rest of a paused run after approve / reject, as the same events as /chat/stream."""
        try:
            events = request.app.state.agent.resume_stream(thread_id, body.approved)
        except NothingPending:
            raise HTTPException(status_code=404, detail=NOT_PENDING)
        return _event_stream(events)

    return app


app = create_app()
