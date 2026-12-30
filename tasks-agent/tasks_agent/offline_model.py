"""A deterministic, rule-based chat model so the agent runs without an API key.

It plays the same role an LLM does in the agent loop: it reads the conversation, answers
with ``tool_calls`` and, once the tool results are in, writes a reply. It understands the
everyday requests in ``evals/requests.jsonl`` (list, show, create, edit, start, close, reopen,
delete), resolves relative due dates against an injected clock, and when a request names a
task by title instead of id it first lists the board and picks the best title match.

It is not meant to compete with a real model; it gives tests, the offline eval and the demo
a stable baseline, and keeps the eval honest about which requests it gets wrong.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable, Iterator, Sequence

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from pydantic import ConfigDict, Field

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
STOPWORDS = {
    "a", "an", "the", "task", "tasks", "card", "to", "for", "of", "my", "on", "as", "and",
    "please", "it", "is", "that", "this", "one", "called", "named", "titled", "about",
}
STATUS_WORDS = {"todo": "TODO", "to do": "TODO", "in progress": "IN_PROGRESS", "doing": "IN_PROGRESS",
                "done": "DONE", "finished": "DONE", "closed": "DONE"}

_ID = re.compile(r"(?:\btasks?\s*|#)(\d+(?:\s*(?:,|and|&)\s*#?\d+)*)", re.I)
_QUOTED = re.compile(r"[\"“'‘]([^\"”'’]+)[\"”'’]")
_ISO = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_PRIORITY = re.compile(r"\b(high|urgent|low|medium|normal)\b(?:[- ]priority)?", re.I)


@dataclass
class Call:
    name: str
    args: dict[str, Any]


@dataclass
class Intent:
    """What the request asks for. ``ids`` or ``title_query`` identifies the target task."""

    action: str  # list | get | create | update | move | delete | unknown
    ids: list[int] = field(default_factory=list)
    title_query: str | None = None
    args: dict[str, Any] = field(default_factory=dict)


# ---- parsing ----------------------------------------------------------------------------

def resolve_date(text: str, today: date) -> date | None:
    """Due date from 'today', 'tomorrow', 'friday', 'next week', 'in 3 days' or an ISO date."""
    lowered = text.lower()
    if match := _ISO.search(lowered):
        try:
            return date.fromisoformat(match.group(1))
        except ValueError:
            return None
    if re.search(r"\btoday\b|\btonight\b", lowered):
        return today
    if re.search(r"\btomorrow\b", lowered):
        return today + timedelta(days=1)
    if match := re.search(r"\bin (\d+) days?\b", lowered):
        return today + timedelta(days=int(match.group(1)))
    if re.search(r"\bnext week\b", lowered):
        return today + timedelta(days=7)
    if re.search(r"\bend of (the )?week\b", lowered):
        return today + timedelta(days=(4 - today.weekday()) % 7)
    for index, name in enumerate(WEEKDAYS):
        if match := re.search(rf"\b(next )?{name}\b", lowered):
            # "friday" is the next Friday; "next friday" skips one still left in this week.
            days = (index - today.weekday()) % 7 or 7
            if match.group(1) and index > today.weekday():
                days += 7
            return today + timedelta(days=days)
    return None


def _priority(text: str) -> str | None:
    match = _PRIORITY.search(text)
    if not match:
        return None
    word = match.group(1).lower()
    return {"urgent": "HIGH", "normal": "MEDIUM"}.get(word, word.upper())


def _ids(text: str) -> list[int]:
    ids: list[int] = []
    for match in _ID.finditer(text):
        ids.extend(int(n) for n in re.findall(r"\d+", match.group(1)))
    return list(dict.fromkeys(ids))


def _strip_date_and_priority(text: str) -> str:
    patterns = [
        r"\s*\b(?:due|by|on|for|to|until|till)\s+(?:next\s+)?(?:today|tonight|tomorrow|next week|end of (?:the )?week|"
        + "|".join(WEEKDAYS) + r"|\d{4}-\d{2}-\d{2}|in \d+ days?)\b",
        r"\s*\b(?:today|tomorrow|next week|in \d+ days?)\b",
        r"\s*,?\s*\b(?:with\s+)?(?:high|urgent|low|medium|normal)(?:[- ]priority)?\b",
        r"\s*\bpriority\b",
    ]
    for pattern in patterns:
        text = re.sub(pattern, "", text, flags=re.I)
    return text.strip(" ,.;:-")


def _title_query(text: str, after: str) -> str | None:
    if match := _QUOTED.search(text):
        return match.group(1).strip()
    match = re.search(after, text, re.I)
    if not match:
        return None
    rest = _strip_date_and_priority(text[match.end():])
    rest = re.sub(r"\s+(?:to|as)\s+(?:todo|to do|in progress|done)\b.*$", "", rest, flags=re.I)
    rest = re.sub(r"\s+(?:task|card)$", "", rest.strip(), flags=re.I)
    return rest or None


def parse_request(text: str, today: date) -> Intent:
    lowered = " ".join(text.lower().split())

    if re.match(r"^(?:please\s+)?(?:add|create|new task|make a (?:new )?task|remind me to)\b", lowered):
        if match := _QUOTED.search(text):
            title = match.group(1)
        else:
            title = re.sub(
                r"^(?:please\s+)?(?:add|create|make)\s+(?:a\s+)?(?:new\s+)?(?:(?:high|low|medium|urgent)[- ]priority\s+)?"
                r"(?:task|todo|card)?\s*(?:to|:|called|for)?\s*|^(?:please\s+)?(?:new task:?|remind me to)\s*",
                "", text.strip(), flags=re.I)
            title = _strip_date_and_priority(title)
        args: dict[str, Any] = {"title": title[:1].upper() + title[1:] if title else title}
        if priority := _priority(lowered):
            args["priority"] = priority
        if due := resolve_date(lowered, today):
            args["due_date"] = due.isoformat()
        if re.search(r"\b(?:in progress|and start it)\b", lowered):
            args["status"] = "IN_PROGRESS"
        return Intent("create", args=args)

    ids = _ids(text)
    question = re.match(r"^(?:what|which|show|list|how many|any)\b", lowered) is not None
    clears_due = re.search(r"\b(?:no due date|(?:remove|clear|drop) the (?:due date|deadline)|no deadline)\b",
                           lowered) is not None

    if re.search(r"\b(?:delete|remove|drop)\b", lowered) and not clears_due:
        return Intent("delete", ids, None if ids else _title_query(text, r"\b(?:delete|remove|drop)\s+"))

    target = None
    if match := re.search(r"\b(?:move|put)\b.*\bto\s+(todo|to do|in progress|done)\b", lowered):
        target = STATUS_WORDS[match.group(1)]
    elif re.search(r"\b(?:reopen|re-open|undo)\b|\bback to (?:todo|to do)\b|\bnot done\b", lowered):
        target = "TODO"
    elif not question and re.search(r"\b(?:close|finish|finished|complete|completed|done with|mark\b.*\bdone)\b|\bdone\b$", lowered):
        target = "DONE"
    elif not question and re.search(r"\b(?:start|begin|work on|pick up)\b", lowered):
        target = "IN_PROGRESS"
    if target:
        verbs = r"\b(?:move|put|reopen|re-open|close|finish|complete|mark|done with|start|begin|work on|pick up)\s+"
        query = None if ids else _title_query(text, verbs)
        return Intent("move", ids, query, {"status": target})

    update: dict[str, Any] = {}
    if match := re.search(r"\brename\b.*?\bto\s+(.+)$", text, re.I):
        update["title"] = match.group(1).strip(" \"'“”.")
    if re.search(r"\bpriority\b|\b(?:bump|lower|raise)\b", lowered) and (p := _priority(
            re.sub(r"^.*?\b(?:to|as)\b", "", lowered) if " to " in lowered or " as " in lowered else lowered)):
        update["priority"] = p
    elif re.search(r"\bmake\b.*\b(?:high|low|medium|urgent)\b", lowered):
        update["priority"] = _priority(lowered)
    if clears_due:
        update["clear_due_date"] = True
    elif re.search(r"\b(?:due|deadline|push|postpone|move)\b", lowered) and (due := resolve_date(lowered, today)):
        update["due_date"] = due.isoformat()
    if re.search(r"\b(?:describe|description)\b", lowered) and (match := re.search(r":\s*(.+)$", text)):
        update["description"] = match.group(1).strip()
    if update:
        query = None
        if not ids:
            if "title" in update:
                query = _title_query(re.sub(r"\s+to\s+.+$", "", text), r"\brename\s+")
            else:
                query = _title_query(text, r"\b(?:make|set|change|bump|lower|raise|push|postpone|move|describe)\s+")
                if query:
                    query = re.sub(r"\s+(?:the\s+)?(?:due date|deadline|priority|description)\b.*$", "", query,
                                   flags=re.I).strip() or None
        return Intent("update", ids, query, update)

    if ids and re.search(r"\b(?:show|get|what(?:'s| is)|details|describe|open|look at)\b", lowered):
        return Intent("get", ids)

    if re.search(r"\b(?:tasks?|board|todo|to-?do list|overdue|in progress|backlog|what'?s left|working on)\b",
                 lowered):
        args = {}
        if re.search(r"\boverdue\b|\blate\b|\bpast due\b", lowered):
            args["overdue"] = True
        if re.search(r"\bin progress\b|\bworking on\b|\bdoing\b|\bstarted\b", lowered):
            args["status"] = "IN_PROGRESS"
        elif re.search(r"\b(?:done|finished|completed|closed)\b", lowered):
            args["status"] = "DONE"
        elif re.search(r"\b(?:todo|to do|not started|backlog)\b", lowered):
            args["status"] = "TODO"
        return Intent("list", args=args)

    return Intent("unknown")


# ---- choosing a task by title -------------------------------------------------------

def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w.rstrip("s") if len(w) > 3 else w for w in words if w not in STOPWORDS}


def match_title(query: str, tasks: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Tasks whose titles best match ``query``; several means it is ambiguous."""
    wanted = _tokens(query)
    if not wanted:
        return []
    exact = [t for t in tasks if t["title"].strip().lower() == query.strip().lower()]
    if exact:
        return exact
    scored = []
    for task in tasks:
        have = _tokens(task["title"])
        overlap = len(wanted & have)
        if overlap:
            scored.append((overlap / len(wanted), overlap / max(len(have), 1), task))
    if not scored:
        return []
    best = max((s[0], s[1]) for s in scored)
    if best[0] < 0.5:
        return []
    return [task for recall, precision, task in scored if (recall, precision) == best]


# ---- replies ----------------------------------------------------------------------------

def _describe(task: dict[str, Any]) -> str:
    bits = [task["status"], task["priority"]]
    if task.get("dueDate"):
        bits.append(f"due {task['dueDate']}")
    if task.get("overdue"):
        bits.append("overdue")
    return f"#{task['id']} {task['title']} ({', '.join(bits)})"


def _reply_for(result: dict[str, Any]) -> str:
    if "error" in result:
        fields = result.get("fields")
        if fields:
            return "The API rejected that: " + "; ".join(f"{k} {v}" for k, v in fields.items()) + "."
        return result.get("message", "Something went wrong.") + "."
    if "tasks" in result:
        if not result["tasks"]:
            return "No tasks match."
        lines = [f"- {_describe(t)}" for t in result["tasks"]]
        return f"{result['count']} task{'s' if result['count'] != 1 else ''}:\n" + "\n".join(lines)
    if "created" in result:
        return f"Created {_describe(result['created'])}."
    if "updated" in result:
        return f"Updated {_describe(result['updated'])}."
    if "moved" in result:
        task = result["moved"]
        verb = {"DONE": "Closed", "IN_PROGRESS": "Started", "TODO": "Moved back to TODO:"}[task["status"]]
        return f"{verb} #{task['id']} {task['title']}."
    if "deleted" in result:
        return f"Deleted task #{result['deleted']}."
    if "id" in result:
        return _describe(result) + (f"\n{result['description']}" if result.get("description") else "")
    return json.dumps(result)


HELP = ("I can list tasks (all, overdue, in progress, done), show a task, create one, change its title, "
        "priority or due date, start, close, reopen or delete it. Refer to a task by id (\"task 3\") or title.")


# ---- the model ----------------------------------------------------------------------------

def _id() -> str:
    return f"call_{uuid.uuid4().hex[:12]}"


class OfflineChatModel(BaseChatModel):
    """Rule-based stand-in for a tool-calling LLM. ``today`` resolves relative due dates."""

    model_config = ConfigDict(arbitrary_types_allowed=True)
    today: Callable[[], date] = Field(default=date.today)

    @property
    def _llm_type(self) -> str:
        return "tasks-agent-offline"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> "OfflineChatModel":
        # The rules already know the tool names; nothing to bind.
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        message = self.respond(messages)
        return ChatResult(generations=[ChatGeneration(message=message)])

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        """Tool calls come as one chunk; a text reply word by word, like a streaming LLM."""
        message = self.respond(messages)
        if message.tool_calls:
            chunk = AIMessageChunk(
                content="",
                tool_call_chunks=[
                    {"name": c["name"], "args": json.dumps(c["args"]), "id": c["id"], "index": i, "type": "tool_call_chunk"}
                    for i, c in enumerate(message.tool_calls)
                ],
            )
            yield ChatGenerationChunk(message=chunk)
            return
        for piece in re.findall(r"\S+\s*|\s+", str(message.content)):
            chunk = ChatGenerationChunk(message=AIMessageChunk(content=piece))
            if run_manager:
                run_manager.on_llm_new_token(piece, chunk=chunk)
            yield chunk

    def respond(self, messages: Sequence[BaseMessage]) -> AIMessage:
        last_human = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=None)
        if last_human is None:
            return AIMessage(content=HELP)
        request = str(messages[last_human].content)
        results = [m for m in messages[last_human + 1:] if isinstance(m, ToolMessage)]
        calls_made = [c for m in messages[last_human + 1:] if isinstance(m, AIMessage) for c in m.tool_calls]
        intent = parse_request(request, self.today())

        if intent.action == "unknown":
            return AIMessage(content=HELP)

        if not calls_made:
            if intent.action in {"list", "create"}:
                return self._calls([Call("list_tasks" if intent.action == "list" else "create_task", intent.args)])
            if intent.ids:
                return self._calls(self._act(intent, intent.ids))
            if intent.title_query:
                return self._calls([Call("list_tasks", {})])
            return AIMessage(content="Which task? Give me its id (\"task 3\") or its title in quotes.")

        parsed = [json.loads(str(m.content)) for m in results]
        lookup_done = calls_made[0]["name"] == "list_tasks" and intent.action not in {"list", "create"}
        if lookup_done and len(calls_made) == 1:
            matches = match_title(intent.title_query or "", parsed[0].get("tasks", []))
            if not matches:
                return AIMessage(content=f"I couldn't find a task matching \"{intent.title_query}\".")
            if len(matches) > 1:
                options = "; ".join(_describe(t) for t in matches)
                return AIMessage(content=f"\"{intent.title_query}\" matches several tasks: {options}. Which one?")
            return self._calls(self._act(intent, [matches[0]["id"]]))

        replies = [_reply_for(r) for r in (parsed[1:] if lookup_done else parsed)]
        return AIMessage(content="\n".join(replies))

    @staticmethod
    def _act(intent: Intent, ids: list[int]) -> list[Call]:
        name = {"get": "get_task", "update": "update_task", "move": "move_task", "delete": "delete_task"}[
            intent.action]
        return [Call(name, {"task_id": task_id, **intent.args}) for task_id in ids]

    @staticmethod
    def _calls(calls: list[Call]) -> AIMessage:
        return AIMessage(
            content="",
            tool_calls=[{"name": c.name, "args": c.args, "id": _id(), "type": "tool_call"} for c in calls],
        )
