"""Turn a LangGraph run into chat events, and events into server-sent events.

Events, in the order a run produces them:

- ``token``: ``{"text"}``, a piece of the model's reply as it is generated
- ``tool_call``: ``{"id", "name", "args"}``, once the model has asked for a tool
- ``tool_result``: ``{"id", "name", "result"}``, once the tool (or a rejection) has answered
- ``confirm_required``: ``{"thread_id", "reply", "pending"}``, the run paused before a delete;
  approve or reject with ``POST /chat/{thread_id}/confirm``. It is the last event of that run.
- ``done``: ``{"thread_id", "reply", "stopped"}``, the run finished

``api.py`` adds ``error``: ``{"message"}`` when the run fails after the stream has started.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Iterator

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from langgraph.errors import GraphRecursionError

from .agent import PendingCall, _parse, confirmation_prompt, text_of

if TYPE_CHECKING:  # pragma: no cover
    from .agent import TasksAgent

Event = tuple[str, dict[str, Any]]


def _tool_results(messages: list[Any]) -> Iterator[Event]:
    for message in messages:
        if isinstance(message, ToolMessage):
            yield "tool_result", {"id": message.tool_call_id, "name": message.name, "result": _parse(message.content)}


def run_events(agent: "TasksAgent", payload: Any, thread_id: str) -> Iterator[Event]:
    reply, stopped = "", False
    config = agent._config(thread_id)
    try:
        for mode, chunk in agent.graph.stream(payload, config, stream_mode=["messages", "updates"]):
            if mode == "messages":
                message, metadata = chunk
                if metadata.get("langgraph_node") == "model" and isinstance(message, (AIMessageChunk, AIMessage)):
                    if text := text_of(message.content):
                        yield "token", {"text": text}
                continue
            for node, update in chunk.items():
                if node == "__interrupt__":
                    pending = [PendingCall(**p) for i in update for p in i.value["pending"]]
                    yield "confirm_required", {
                        "thread_id": thread_id,
                        "reply": confirmation_prompt(pending),
                        "pending": [p.as_dict() for p in pending],
                    }
                    return
                if not update:
                    continue
                stopped = stopped or bool(update.get("stopped"))
                messages = update.get("messages", [])
                for message in messages:
                    if isinstance(message, AIMessage):
                        for call in message.tool_calls:
                            yield "tool_call", {"id": call["id"], "name": call["name"], "args": call["args"]}
                        if not message.tool_calls:
                            reply = text_of(message.content)
                yield from _tool_results(messages)
    except GraphRecursionError:
        stopped = True
    agent.checkpointer.delete_thread(thread_id)
    if stopped:
        reply = f"I stopped after {agent.max_steps} steps without finishing; please be more specific."
    yield "done", {"thread_id": thread_id, "reply": reply, "stopped": stopped}


def sse(event: str, data: dict[str, Any]) -> str:
    """One server-sent event. JSON has no raw newlines, so one ``data:`` line is enough."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"
