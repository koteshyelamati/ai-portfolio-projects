"""The tool-calling loop: model -> tools -> model, until the model answers in text."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from .offline_model import OfflineChatModel

DEFAULT_MAX_STEPS = 6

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
class AgentResult:
    reply: str
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    model_turns: int = 0
    stopped: bool = False  # hit the step limit before the model answered


def build_graph(model: BaseChatModel, tools: list[BaseTool]):
    bound = model.bind_tools(tools)

    def call_model(state: MessagesState) -> dict[str, list[BaseMessage]]:
        return {"messages": [bound.invoke(state["messages"])]}

    graph = StateGraph(MessagesState)
    graph.add_node("model", call_model)
    graph.add_node("tools", ToolNode(tools))
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", tools_condition, {"tools": "tools", END: END})
    graph.add_edge("tools", "model")
    return graph.compile()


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
                records.append(ToolCallRecord(call["name"], dict(call["args"]), results.get(call["id"])))
    return records, turns


class TasksAgent:
    def __init__(
        self,
        model: BaseChatModel,
        tools: list[BaseTool],
        *,
        today: Callable[[], date] = date.today,
        max_steps: int = DEFAULT_MAX_STEPS,
    ) -> None:
        self.graph = build_graph(model, tools)
        self.today = today
        self.max_steps = max_steps

    def run(self, request: str, history: list[BaseMessage] | None = None) -> AgentResult:
        today = self.today()
        system = SystemMessage(SYSTEM_PROMPT.format(today=today.isoformat(), weekday=today.strftime("%A")))
        messages: list[BaseMessage] = [system, *(history or []), HumanMessage(request)]
        # Model and tool turns are graph steps: this allows max_steps model turns.
        config = {"recursion_limit": self.max_steps * 2 - 1}
        try:
            final = self.graph.invoke({"messages": messages}, config)["messages"]
        except GraphRecursionError:
            return AgentResult(
                reply=f"I stopped after {self.max_steps} steps without finishing; please be more specific.",
                stopped=True,
            )
        records, turns = summarize(final)
        last = final[-1]
        reply = str(last.content) if isinstance(last, AIMessage) else ""
        return AgentResult(reply=reply, tool_calls=records, model_turns=turns)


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
