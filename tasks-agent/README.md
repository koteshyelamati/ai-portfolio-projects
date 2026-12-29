# tasks-agent

A LangChain tool-calling agent for the [springboot-angular-tasks](../springboot-angular-tasks/)
board. Ask in plain English ("close the login bug", "add a task to book the venue due friday,
high priority", "what's overdue?") and it calls the board's REST API through typed tools,
then answers with what it did.

**Status:** 🚧 In progress. Day 1 of 3 done: client, tools, agent loop, offline eval, API and CLI.
Next: a confirmation step before deletes (LangGraph `interrupt()`), a streaming endpoint and a
React chat panel (day 2), then Lambda + API Gateway next to the tasks stack (day 3).

## How it works

```
request ──▶ model ──tool_calls──▶ ToolNode ──JSON results──▶ model ──▶ reply
              ▲                        │
              └─────── (until the model answers in text, at most 6 model turns)
```

| Module | What it does |
|---|---|
| `client.py` | Typed `httpx` client for `/api/tasks`. RFC 7807 problems become `TaskNotFound`, `ValidationFailed` (with the field map), `Conflict`, `ApiUnavailable` |
| `tools.py` | Six `StructuredTool`s with pydantic schemas: `list_tasks`, `get_task`, `create_task`, `update_task`, `move_task`, `delete_task`. API errors are returned to the model as `{"error": ...}` results so it can recover or explain |
| `agent.py` | LangGraph `StateGraph` (model → `ToolNode` → model) with a step limit, a system prompt carrying today's date, and a trace of every tool call. `TASKS_AGENT_LLM=openai` uses `ChatOpenAI` |
| `offline_model.py` | A rule-based `BaseChatModel` that emits real `tool_calls`, so tests, the eval and the demo run with no API key (see below) |
| `fake_backend.py` | The tasks API in memory on `httpx.MockTransport`: same urgency order, `overdue` flag, filters, limits and problem+json errors as the Spring service |
| `evaluate.py` | Scores the agent on `evals/requests.jsonl` |
| `api.py`, `cli.py` | `POST /chat` and `python -m tasks_agent` |

A few details that matter:

- **Partial edits.** The API's `PUT` replaces every field, so `update_task` reads the task and
  sends it back with only the requested changes. Without that, "make task 3 high priority"
  would wipe its due date and description.
- **Titles, not ids.** When a request names a task by title, the agent lists the board first and
  acts on the match. If several tasks match ("close the bug" with two bugs) it asks which one
  instead of guessing; if none match it says so. Both cases make no writes, and the eval checks that.
- **Relative dates** ("friday", "next friday", "in 10 days", "end of week") are resolved from
  the date in the system prompt; the clock is injected so tests are stable.

## Offline model

`OfflineChatModel` reads the conversation the way an LLM would: on the first turn it returns
`tool_calls`; once the `ToolMessage`s are in, it writes the reply (or, after a title lookup,
makes the second call). It covers lists with filters, show, create (title, priority, due date,
start column), rename / priority / due date / description edits, start / close / reopen / move,
delete, several ids at once ("close tasks 1 and 5"), and anything else gets a help message. It
is a baseline, not a replacement for a model; the same loop and eval run with `ChatOpenAI`.

## Evaluation

`evals/board.json` seeds a six-task board (today is fixed at 2026-12-29) and
`evals/requests.jsonl` holds 24 requests with the expected tool calls. Each case runs against a
fresh board and passes when:

1. the tool calls match in order (each expected argument present with that value; extra
   arguments allowed, but an unasked `list_tasks` filter is a different question),
2. the board ends in the expected state (`state`, `created`, `deleted`, or `unchanged` for
   read-only and refused requests; any unexpected create or delete fails the case), and
3. the reply mentions what it should (`reply_contains`).

Call precision and recall are reported over individual calls, so an agent that does the right
thing plus an extra write still loses points.

```bash
python -m tasks_agent.evaluate                       # report
python -m tasks_agent.evaluate --min-pass-rate 1.0   # exit 1 below the bar (CI does this)
python -m tasks_agent.evaluate --json                # full per-case report
TASKS_AGENT_LLM=openai python -m tasks_agent.evaluate  # same cases against a real model
```

Offline score: **24/24, call precision 1.00, recall 1.00**. CI holds it there. The eval earned
its place on day 1: it caught "remind me to renew the TLS certificate in 10 days" creating a
task titled "… in 10 days", and the scorer's own tests caught `move_task`'s `status` argument
being treated like a list filter.

## Quick start

Needs Python 3.11+.

```bash
cd tasks-agent
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest                 # 85 tests, no network, no LLM

# Demo board in memory
python -m tasks_agent --fake --trace "close the login bug"
python -m tasks_agent --fake      # prompt loop

# Against the real API (start springboot-angular-tasks first)
python -m tasks_agent --api-url http://localhost:8080 "what's overdue?"
```

Example:

```text
$ python -m tasks_agent --fake --trace "push the release notes to next friday"
  -> list_tasks({})
     {"count": 6, "tasks": [...]}
  -> update_task({"task_id": 2, "due_date": "2027-01-08"})
     {"updated": {"id": 2, "title": "Write release notes", "status": "TODO", "priority": "MEDIUM", "dueDate": "2027-01-08"}}
Updated #2 Write release notes (TODO, MEDIUM, due 2027-01-08).
```

## HTTP API

```bash
TASKS_AGENT_FAKE=1 uvicorn tasks_agent.api:app --port 8000
curl -s localhost:8000/chat -H 'content-type: application/json' \
     -d '{"message": "close the login bug"}'
```

| Method | Path | Body / response |
|---|---|---|
| `POST` | `/chat` | `{"message": "...", "history": [{"role": "user"\|"assistant", "content": "..."}]}` → `{"reply", "tool_calls": [{"name", "args", "result"}], "stopped"}`. Message ≤ 2000 chars, ≤ 20 history turns |
| `GET` | `/healthz` | `{"status": "ok"}` |

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `TASKS_API_URL` | `http://localhost:8080` | springboot-angular-tasks base URL |
| `TASKS_AGENT_LLM` | `offline` | `offline` or `openai` (`pip install langchain-openai`, set `OPENAI_API_KEY`) |
| `TASKS_AGENT_MODEL` | `gpt-4o-mini` | OpenAI model name |
| `TASKS_AGENT_FAKE` | off | `1` serves the in-memory demo board instead of calling the API |
| `TASKS_AGENT_MAX_STEPS` | `6` | Most model turns per request (1–20) |

## Tests

85 pytest tests: client and fake backend (ordering, filters, errors, network failure), tools
(partial updates, error results), offline model (dates, parsing, title matching), the agent loop
(two-round lookups, ambiguity, parallel calls, step limit with a looping model), the scorer (a
careless model that deletes everything scores 0 and the state checks say why), the API and the
CLI. The `tasks-agent` workflow runs them on Python 3.11–3.13 and then the eval.
