"""The tool-calling loop: model -> tools -> model, until the model answers in text."""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Callable, Iterator, Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt

from .offline_model import OfflineChatModel
from .tools import DESTRUCTIVE_TOOLS

DEFAULT_MAX_STEPS = 6
DEFAULT_PAUSE_TTL = 15 * 60  # seconds a paused delete waits for approval
SWEEP_INTERVAL = 60  # seconds between sweeps for abandoned threads

SYSTEM_PROMPT = """You manage a task board through tools. Today is {today} ({weekday}).
- Statuses: TODO, IN_PROGRESS, DONE. "Start" means IN_PROGRESS, "close"/"finish" means DONE,
  "reopen" means TODO. Use move_task for status changes and update_task for other fields.
- Due dates are ISO dates; resolve words like "tomorrow" or "friday" from today's date.
- If the user names a task by title, call list_tasks first and use the id of the matching task.
  If several tasks match, ask which one instead of guessing.
- Only delete when the user says delete or remove; closing a task is move_task to DONE.
- Answer briefly and mention task ids."""


@dataclass
class ToolCallRecord:
    name: str
    args: dict[str, Any]
    result: Any

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "args": self.args, "result": self.result}


@dataclass
class PendingCall:
    """A destructive tool call waiting for the user to approve or reject it."""

    id: str
    name: str
    args: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "args": self.args}


@dataclass
class AgentResult:
    reply: str
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    model_turns: int = 0
    stopped: bool = False  # hit the step limit before the model answered
    thread_id: str | None = None
    pending: list[PendingCall] = field(default_factory=list)  # non-empty: resume() to continue

    @property
    def awaiting_confirmation(self) -> bool:
        return bool(self.pending)


class NothingPending(LookupError):
    """resume() was called for a thread that is not waiting for a confirmation."""

    def __init__(self, thread_id: str) -> None:
        super().__init__(f"Thread {thread_id} has nothing waiting for confirmation")
        self.thread_id = thread_id


class AgentState(MessagesState):
    stopped: bool


def describe_call(call: PendingCall) -> str:
    if call.name == "delete_task" and "task_id" in call.args:
        return f"delete task {call.args['task_id']}"
    args = ", ".join(f"{k}={v!r}" for k, v in call.args.items())
    return f"{call.name}({args})"


def confirmation_prompt(pending: list[PendingCall]) -> str:
    return "Please confirm: " + "; ".join(describe_call(c) for c in pending) + ". Approve or reject?"


def _rejection(call: dict[str, Any]) -> ToolMessage:
    what = describe_call(PendingCall(call["id"], call["name"], dict(call["args"])))
    body = {"error": "rejected", "message": f"Not confirmed, so I did not {what}"}
    return ToolMessage(json.dumps(body), tool_call_id=call["id"], name=call["name"])


def _turns_since_request(messages: list[BaseMessage]) -> int:
    start = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1) + 1
    return sum(isinstance(m, AIMessage) for m in messages[start:])


def build_graph(
    model: BaseChatModel,
    tools: list[BaseTool],
    *,
    max_steps: int = DEFAULT_MAX_STEPS,
    confirm: frozenset[str] = DESTRUCTIVE_TOOLS,
    checkpointer: BaseCheckpointSaver | None = None,
):
    """model -> tools -> model, with a ``confirm`` stop before any call named in ``confirm``.

    The confirm node calls ``interrupt()``; the graph resumes with ``Command(resume=...)``
    carrying ``{"approved": bool}``. Approved calls run in the tool node. Rejected destructive
    calls get a ``rejected`` result instead, and the other calls of that turn still run.
    """
    bound = model.bind_tools(tools)
    by_name = {tool.name: tool for tool in tools}

    def call_model(state: AgentState) -> dict[str, Any]:
        if _turns_since_request(state["messages"]) >= max_steps:
            return {"stopped": True}
        return {"messages": [bound.invoke(state["messages"])]}

    def route(state: AgentState) -> str:
        last = state["messages"][-1]
        if state.get("stopped") or not isinstance(last, AIMessage) or not last.tool_calls:
            return END
        if any(call["name"] in confirm for call in last.tool_calls):
            return "confirm"
        return "tools"

    def confirm_calls(state: AgentState) -> Command[Literal["tools", "model"]]:
        calls = state["messages"][-1].tool_calls
        pending = [PendingCall(c["id"], c["name"], dict(c["args"])).as_dict() for c in calls if c["name"] in confirm]
        decision = interrupt({"pending": pending})
        approved = decision.get("approved") if isinstance(decision, dict) else decision
        if approved is True:
            return Command(goto="tools")
        results = [_rejection(c) if c["name"] in confirm else by_name[c["name"]].invoke(c) for c in calls]
        return Command(goto="model", update={"messages": results})

    graph = StateGraph(AgentState)
    graph.add_node("model", call_model)
    graph.add_node("confirm", confirm_calls)
    graph.add_node("tools", ToolNode(tools))
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", route, ["tools", "confirm", END])
    graph.add_edge("tools", "model")
    return graph.compile(checkpointer=checkpointer or InMemorySaver())


def text_of(content: Any) -> str:
    """The text in a message's content, which is a string or a list of content blocks.

    Anthropic and newer OpenAI models stream lists like ``[{"type": "text", "text": "Hi"}]``;
    sending ``str()`` of that list to the client shows the user a Python repr. Tool-use and
    reasoning blocks carry no reply text and are skipped.
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "".join(parts)
    return ""


def _parse(content: Any) -> Any:
    try:
        return json.loads(content)
    except (TypeError, ValueError):
        return content


def summarize(messages: list[BaseMessage]) -> tuple[list[ToolCallRecord], int]:
    """Tool calls and model turns since the last user message; earlier history is not counted."""
    start = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1) + 1
    messages = messages[start:]
    results = {m.tool_call_id: _parse(m.content) for m in messages if isinstance(m, ToolMessage)}
    records: list[ToolCallRecord] = []
    turns = 0
    for message in messages:
        if isinstance(message, AIMessage):
            turns += 1
            for call in message.tool_calls:
                if call["id"] in results:  # a call still waiting for confirmation has no result yet
                    records.append(ToolCallRecord(call["name"], dict(call["args"]), results[call["id"]]))
    return records, turns


def _age(created_at: str | None, now: float) -> float:
    """Seconds since a checkpoint's ISO timestamp; unknown timestamps count as new."""
    if not created_at:
        return 0.0
    try:
        return now - datetime.fromisoformat(created_at).timestamp()
    except ValueError:
        return 0.0


class TasksAgent:
    """Runs one request per thread. A run that reaches a destructive call pauses and returns
    ``pending``; ``resume(thread_id, approved)`` finishes it. Finished threads are dropped
    from the checkpointer, so only paused ones are kept.

    A paused thread expires ``pause_ttl`` seconds after it paused: it can no longer be
    confirmed, and it is deleted. Checkpointers that expire items themselves (the DynamoDB
    one sets ``expires_items``) are not swept; for the others, ``run()`` and ``stream()``
    sweep abandoned threads at most once a minute.
    """

    def __init__(
        self,
        model: BaseChatModel,
        tools: list[BaseTool],
        *,
        today: Callable[[], date] = date.today,
        max_steps: int = DEFAULT_MAX_STEPS,
        confirm: frozenset[str] = DESTRUCTIVE_TOOLS,
        checkpointer: BaseCheckpointSaver | None = None,
        pause_ttl: float | None = DEFAULT_PAUSE_TTL,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.checkpointer = checkpointer or InMemorySaver()
        self.pause_ttl = pause_ttl
        self.clock = clock
        self._last_sweep = float("-inf")
        self._sweep_lock = threading.Lock()
        self.graph = build_graph(
            model, tools, max_steps=max_steps, confirm=confirm, checkpointer=self.checkpointer
        )
        self.today = today
        self.max_steps = max_steps
        # Two confirms for the same thread must not both run the call: a resume claims the
        # thread first, and a second one finds it claimed and gets NothingPending.
        self._resume_lock = threading.Lock()
        self._claimed: set[str] = set()

    def _config(self, thread_id: str) -> dict[str, Any]:
        # The model node enforces max_steps; the recursion limit is only a backstop.
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": self.max_steps * 4 + 4}

    def run(
        self, request: str, history: list[BaseMessage] | None = None, *, thread_id: str | None = None
    ) -> AgentResult:
        today = self.today()
        system = SystemMessage(SYSTEM_PROMPT.format(today=today.isoformat(), weekday=today.strftime("%A")))
        messages: list[BaseMessage] = [system, *(history or []), HumanMessage(request)]
        thread_id = thread_id or uuid.uuid4().hex
        self._maybe_sweep()
        return self._invoke({"messages": messages, "stopped": False}, thread_id)

    def stream(
        self, request: str, history: list[BaseMessage] | None = None, *, thread_id: str | None = None
    ) -> Iterator[tuple[str, dict[str, Any]]]:
        """Like run(), as ``(event, data)`` pairs; see ``tasks_agent.streaming``."""
        from .streaming import run_events

        today = self.today()
        system = SystemMessage(SYSTEM_PROMPT.format(today=today.isoformat(), weekday=today.strftime("%A")))
        messages: list[BaseMessage] = [system, *(history or []), HumanMessage(request)]
        self._maybe_sweep()
        yield from run_events(self, {"messages": messages, "stopped": False}, thread_id or uuid.uuid4().hex)

    def pending(self, thread_id: str) -> list[PendingCall]:
        """The calls waiting in a thread; an expired pause is deleted and has none."""
        snapshot = self.graph.get_state(self._config(thread_id))
        if not snapshot.interrupts:
            return []
        if self._expired(snapshot.created_at):
            self.checkpointer.delete_thread(thread_id)
            return []
        return [PendingCall(**p) for i in snapshot.interrupts for p in i.value["pending"]]

    def _expired(self, created_at: str | None) -> bool:
        return self.pause_ttl is not None and _age(created_at, self.clock()) > self.pause_ttl

    def expire_paused(self) -> int:
        """Delete threads whose newest checkpoint is older than ``pause_ttl``; returns how many."""
        if self.pause_ttl is None:
            return 0
        newest: dict[str, str] = {}
        for item in self.checkpointer.list(None):
            thread_id = item.config["configurable"]["thread_id"]
            ts = item.checkpoint.get("ts", "")
            if ts > newest.get(thread_id, ""):
                newest[thread_id] = ts
        expired = [t for t, ts in newest.items() if self._expired(ts)]
        for thread_id in expired:
            self.checkpointer.delete_thread(thread_id)
        return len(expired)

    def _maybe_sweep(self) -> None:
        if self.pause_ttl is None or getattr(self.checkpointer, "expires_items", False):
            return
        now = self.clock()
        with self._sweep_lock:
            if now - self._last_sweep < SWEEP_INTERVAL:
                return
            self._last_sweep = now
        self.expire_paused()

    def _claim(self, thread_id: str) -> None:
        with self._resume_lock:
            if thread_id in self._claimed or not self.pending(thread_id):
                raise NothingPending(thread_id)
            self._claimed.add(thread_id)

    def _release(self, thread_id: str) -> None:
        with self._resume_lock:
            self._claimed.discard(thread_id)

    def resume(self, thread_id: str, approved: bool) -> AgentResult:
        self._claim(thread_id)
        try:
            return self._invoke(Command(resume={"approved": approved}), thread_id)
        finally:
            self._release(thread_id)

    def resume_stream(self, thread_id: str, approved: bool) -> Iterator[tuple[str, dict[str, Any]]]:
        """Like resume(), as events. Raises NothingPending at once, before any event, so the
        API can still answer 404; the thread stays claimed until the events are consumed."""
        from .streaming import run_events

        self._claim(thread_id)

        def events() -> Iterator[tuple[str, dict[str, Any]]]:
            try:
                yield from run_events(self, Command(resume={"approved": approved}), thread_id)
            finally:
                self._release(thread_id)

        return events()

    def _invoke(self, payload: Any, thread_id: str) -> AgentResult:
        try:
            out = self.graph.invoke(payload, self._config(thread_id))
        except GraphRecursionError:
            out = {"stopped": True, "messages": []}
        interrupts = out.get("__interrupt__") or []
        records, turns = summarize(out["messages"])
        if interrupts:
            pending = [PendingCall(**p) for i in interrupts for p in i.value["pending"]]
            return AgentResult(confirmation_prompt(pending), records, turns, thread_id=thread_id, pending=pending)
        self.checkpointer.delete_thread(thread_id)
        if out.get("stopped"):
            reply = f"I stopped after {self.max_steps} steps without finishing; please be more specific."
            return AgentResult(reply, records, turns, stopped=True, thread_id=thread_id)
        last = out["messages"][-1]
        reply = text_of(last.content) if isinstance(last, AIMessage) else ""
        return AgentResult(reply=reply, tool_calls=records, model_turns=turns, thread_id=thread_id)


def build_model(provider: str | None = None, today: Callable[[], date] = date.today) -> BaseChatModel:
    """``offline`` (default) or ``openai`` (needs langchain-openai and OPENAI_API_KEY)."""
    provider = (provider or os.getenv("TASKS_AGENT_LLM", "offline")).lower()
    if provider == "offline":
        return OfflineChatModel(today=today)
    if provider == "openai":
        try:
            from langchain_openai import ChatOpenAI
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError("TASKS_AGENT_LLM=openai needs `pip install langchain-openai`") from exc
        return ChatOpenAI(model=os.getenv("TASKS_AGENT_MODEL", "gpt-4o-mini"), temperature=0)
    raise ValueError(f"Unknown TASKS_AGENT_LLM '{provider}' (use offline or openai)")
