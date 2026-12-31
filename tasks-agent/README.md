# tasks-agent

A LangChain tool-calling agent for the [springboot-angular-tasks](../springboot-angular-tasks/)
board. Ask in plain English ("close the login bug", "add a task to book the venue due friday,
high priority", "what's overdue?") and it calls the board's REST API through typed tools,
then answers with what it did.

**Status:** ✅ Complete (2026-12-29 → 2026-12-31). Day 1 built the client, tools, agent loop,
offline eval, API and CLI. Day 2 added approval before deletes (LangGraph `interrupt()` +
checkpointer), `POST /chat/stream` over server-sent events and a React chat panel in
[`web/`](web/). Day 3 packaged it for AWS: Lambda behind CloudFront with a streaming function URL,
paused threads in DynamoDB with a TTL, a streaming confirm, and a deploy workflow with a smoke
test (see [`deploy/DEPLOY.md`](deploy/DEPLOY.md)).

![Chat panel asking before a delete](web/docs/panel-confirm.png)

## How it works

```
request ──▶ model ──tool_calls──▶ ToolNode ──JSON results──▶ model ──▶ reply
              ▲  │                     │
              │  └─ delete_task? ─▶ confirm ── interrupt() ── wait for approve / reject
              └─────── (until the model answers in text, at most 6 model turns)
```

| Module | What it does |
|---|---|
| `client.py` | Typed `httpx` client for `/api/tasks`. RFC 7807 problems become `TaskNotFound`, `ValidationFailed` (with the field map), `Conflict`, `ApiUnavailable` |
| `tools.py` | Six `StructuredTool`s with pydantic schemas: `list_tasks`, `get_task`, `create_task`, `update_task`, `move_task`, `delete_task`. API errors are returned to the model as `{"error": ...}` results so it can recover or explain |
| `agent.py` | LangGraph `StateGraph` (model → `ToolNode` → model, with a `confirm` node before destructive calls), a checkpointer per thread, a step limit, a system prompt carrying today's date, and a trace of every tool call. `TASKS_AGENT_LLM=openai` uses `ChatOpenAI` |
| `dynamo_checkpoint.py` | A LangGraph `BaseCheckpointSaver` on DynamoDB with a TTL attribute, so a delete paused on one Lambda instance can be confirmed on another |
| `streaming.py` | The same run as `token` / `tool_call` / `tool_result` / `confirm_required` / `done` events, and their SSE encoding |
| `offline_model.py` | A rule-based `BaseChatModel` that emits real `tool_calls`, so tests, the eval and the demo run with no API key (see below) |
| `fake_backend.py` | The tasks API in memory on `httpx.MockTransport`: same urgency order, `overdue` flag, filters, limits and problem+json errors as the Spring service |
| `evaluate.py` | Scores the agent on `evals/requests.jsonl` |
| `api.py`, `cli.py` | `POST /chat`, `/chat/stream`, `/chat/{thread_id}/confirm`, and `python -m tasks_agent` |
| `web/` | React 19 + Vite chat panel: streamed reply, tool-call trace, approve / reject prompt |
| `deploy/` | Lambda zip build, CloudFormation (function URL, DynamoDB, S3, CloudFront), OIDC roles, template checks |
| `scripts/smoke_test.py` | Health, chat, stream, reject then approve a delete; run in CI and after each deploy |

A few details that matter:

- **Partial edits.** The API's `PUT` replaces every field, so `update_task` reads the task and
  sends it back with only the requested changes. Without that, "make task 3 high priority"
  would wipe its due date and description.
- **Titles, not ids.** When a request names a task by title, the agent lists the board first and
  acts on the match. If several tasks match ("close the bug" with two bugs) it asks which one
  instead of guessing; if none match it says so. Both cases make no writes, and the eval checks that.
- **Relative dates** ("friday", "next friday", "in 10 days", "end of week") are resolved from
  the date in the system prompt; the clock is injected so tests are stable.

## Confirming deletes

`delete_task` is in `tools.DESTRUCTIVE_TOOLS`. When the model asks for it, the graph routes to a
`confirm` node instead of the tool node. That node calls `interrupt({"pending": [...]})`, the
checkpointer saves the thread, and the run returns `pending` calls and a `thread_id` without
touching the board. `TasksAgent.resume(thread_id, approved)` (or
`POST /chat/{thread_id}/confirm`) resumes the graph with `Command(resume={"approved": ...})`:

- **approved:** the turn's calls run in the tool node and the model writes the reply;
- **rejected:** each destructive call gets a `{"error": "rejected"}` result and the other calls of
  the same turn still run, so "close 1 and delete 2" closes 1 and keeps 2. The model then says
  what it did not do ("Not confirmed, so I did not delete task 4.").

Each request gets its own thread, and a thread is dropped from the checkpointer as soon as its
run finishes, so only paused runs are stored. They are kept in memory by default. Set
`TASKS_AGENT_CHECKPOINT_DB` to a file to use `SqliteSaver`, and a paused delete survives an API
restart (there is a test for that), or `TASKS_AGENT_CHECKPOINT_TABLE` to a DynamoDB table for
Lambda. A resume claims its thread first, so two clicks on "Approve" delete once.

A pause expires after `TASKS_AGENT_PAUSE_TTL` seconds (15 minutes): an old pause can't be
confirmed (404) and is deleted, so an Approve clicked the next morning does not delete a task
the user has forgotten about. `run()` sweeps abandoned pauses out of the in-memory and SQLite
savers at most once a minute; the DynamoDB saver writes an `expires_at` TTL attribute instead
and skips expired items on read, since DynamoDB deletes them late.
The CLI asks `[y/N]`, and anything but `y` rejects. `TASKS_AGENT_CONFIRM=0` turns the step off.

## Streaming

`POST /chat/stream` takes the same body as `/chat` and answers with `text/event-stream`:

| Event | Data |
|---|---|
| `tool_call` | `{"id", "name", "args"}` as soon as the model asks for a tool |
| `tool_result` | `{"id", "name", "result"}` once the tool (or a rejection) answers |
| `token` | `{"text"}`, a piece of the reply |
| `confirm_required` | `{"thread_id", "reply", "pending"}`, the last event of a paused run; finish it with `/chat/{thread_id}/confirm/stream` (or the JSON `/confirm`) |
| `done` | `{"thread_id", "reply", "stopped"}` |
| `error` | `{"message"}` if the agent fails mid-stream (the status line is already sent) |

Events come from `graph.stream(stream_mode=["messages", "updates"])`: `messages` for tokens,
`updates` for tool calls, results and the interrupt. `POST /chat/{thread_id}/confirm/stream`
takes `{"approved": bool}` and streams the rest of the run the same way: the paused calls'
`tool_result`s, the reply's tokens, then `done`. It answers 404 before any event when nothing is
waiting, so the client can tell an expired pause from a failed stream. Reply text is read with `text_of()`,
which joins the `text` blocks when a model streams `content` as a list of content blocks
(Anthropic and newer OpenAI models do). Sending `str()` of that list shows the user a Python repr;
that bug is [neul-labs/fastagentic#36](https://github.com/neul-labs/fastagentic/issues/36), and a
test here streams block lists to check it. The offline model streams replies word by word and
tool calls as `tool_call_chunks`, so the token path is exercised without an LLM.

```bash
curl -sN localhost:8000/chat/stream -H 'content-type: application/json' -d '{"message": "what is overdue?"}'
event: tool_call
data: {"id":"call_40d8c3487726","name":"list_tasks","args":{"overdue":true}}

event: tool_result
data: {"id":"call_40d8c3487726","name":"list_tasks","result":{"count":2,"tasks":[...]}}

event: token
data: {"text":"2 "}
...
```

## Web panel

```bash
TASKS_AGENT_FAKE=1 uvicorn tasks_agent.api:app --port 8000   # terminal 1
cd web && npm ci && npm run dev                               # terminal 2, http://localhost:5175
```

Vite proxies `/chat` to the API (`API_URL` overrides the target), so no CORS setup is needed.
The panel reads `/chat/stream` with `fetch` (EventSource cannot POST), keeps state in a pure
reducer (`src/lib/chat.ts`), sends finished turns as history (at most 20, the API's limit),
and shows the trace with each call's result. A paused delete shows "waiting for your approval"
in the trace, the composer is locked, and Approve / Reject posts to the confirm endpoint. 30
Vitest + Testing Library tests cover the SSE reader, the client, the reducer, the components and
the whole flow against a fake API. The `tasks-agent-web` workflow runs lint, typecheck, tests
and the build.

## Offline model

`OfflineChatModel` reads the conversation the way an LLM would: on the first turn it returns
`tool_calls`; once the `ToolMessage`s are in, it writes the reply (or, after a title lookup,
makes the second call). It covers lists with filters, show, create (title, priority, due date,
start column), rename / priority / due date / description edits, start / close / reopen / move,
delete, several ids at once ("close tasks 1 and 5"), and anything else gets a help message. It
is a baseline, not a replacement for a model; the same loop and eval run with `ChatOpenAI`.

## Evaluation

`evals/board.json` seeds a six-task board (today is fixed at 2026-12-29) and
`evals/requests.jsonl` holds 26 requests with the expected tool calls. Each case runs against a
fresh board and passes when:

1. the tool calls match in order (each expected argument present with that value; extra
   arguments allowed, but an unasked `list_tasks` filter is a different question),
2. the board ends in the expected state (`state`, `created`, `deleted`, or `unchanged` for
   read-only and refused requests; any unexpected create or delete fails the case), and
3. the reply mentions what it should (`reply_contains`), and
4. confirmation went as the case says. A case that deletes carries `"confirm": true` or
   `false`, and the runner answers the pause with it. A pause in a case without `confirm` is a
   problem (the runner approves it anyway, so the state checks see what the model would have
   done), and so is a `confirm` case that never pauses.

Call precision and recall are reported over individual calls, so an agent that does the right
thing plus an extra write still loses points.

```bash
python -m tasks_agent.evaluate                       # report
python -m tasks_agent.evaluate --min-pass-rate 1.0   # exit 1 below the bar (CI does this)
python -m tasks_agent.evaluate --json                # full per-case report
TASKS_AGENT_LLM=openai python -m tasks_agent.evaluate  # same cases against a real model
```

Offline score: **26/26, call precision 1.00, recall 1.00**. CI holds it there. The eval earned
its place on day 1: it caught "remind me to renew the TLS certificate in 10 days" creating a
task titled "… in 10 days", and the scorer's own tests caught `move_task`'s `status` argument
being treated like a list filter.

## Quick start

Needs Python 3.11+.

```bash
cd tasks-agent
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest                 # 159 tests, no network, no LLM, no AWS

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
| `POST` | `/chat` | `{"message": "...", "history": [{"role": "user"\|"assistant", "content": "..."}]}` → `{"reply", "tool_calls": [{"name", "args", "result"}], "stopped", "thread_id", "pending": [{"id", "name", "args"}]}`. Message ≤ 2000 chars, ≤ 20 history turns |
| `POST` | `/chat/stream` | Same body; server-sent events (see [Streaming](#streaming)) |
| `POST` | `/chat/{thread_id}/confirm` | `{"approved": true\|false}` → the same response as `/chat`. 404 when nothing in the thread is waiting (or the pause expired) |
| `POST` | `/chat/{thread_id}/confirm/stream` | Same body; the rest of the run as server-sent events |
| `GET` | `/healthz` | `{"status": "ok"}` |

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `TASKS_API_URL` | `http://localhost:8080` | springboot-angular-tasks base URL |
| `TASKS_AGENT_LLM` | `offline` | `offline` or `openai` (`pip install langchain-openai`, set `OPENAI_API_KEY`) |
| `TASKS_AGENT_MODEL` | `gpt-4o-mini` | OpenAI model name |
| `TASKS_AGENT_FAKE` | off | `1` serves the in-memory demo board instead of calling the API |
| `TASKS_AGENT_MAX_STEPS` | `6` | Most model turns per request (1–20) |
| `TASKS_AGENT_CONFIRM` | on | `0` / `false` runs deletes without asking |
| `TASKS_AGENT_CHECKPOINT_DB` | unset (memory) | SQLite file for paused threads, so they survive a restart |
| `TASKS_AGENT_CHECKPOINT_TABLE` | unset | DynamoDB table (`pk`/`sk` keys, `expires_at` TTL) for paused threads; not with `_DB` |
| `TASKS_AGENT_PAUSE_TTL` | `900` | Seconds a paused delete can still be confirmed; `0` keeps pauses forever |
| `TASKS_AGENT_ORIGIN_SECRET` | unset | When set, every route but `/healthz` needs a matching `X-Origin-Verify` header (CloudFront sends it) |
| `OPENAI_API_KEY_SECRET_ARN` | unset | Secrets Manager secret to read `OPENAI_API_KEY` from at start-up (Lambda) |

## Tests

159 pytest tests: client and fake backend (ordering, filters, errors, network failure), tools
(partial updates, error results), offline model (dates, parsing, title matching), the agent loop
(two-round lookups, ambiguity, parallel calls, step limit with a looping model), confirmation
(approve, reject, a mixed turn, concurrent confirms, resume after a restart with SQLite), pause
expiry and the sweep, the DynamoDB saver on moto (a pause on one agent instance confirmed on
another, TTL, list order, write semantics), streaming (event order, content-block chunks, the
step limit), the scorer (a careless model that deletes everything scores 0 and the state checks
say why), the API (streaming confirm, origin check), the settings and the CLI. 16 more in
`deploy/tests` check the templates against the code. The `tasks-agent` workflow runs pytest on
Python 3.11–3.13, the eval, the smoke test against uvicorn (with and without the origin check)
and against the built Lambda package; `tasks-agent-web` runs the panel's 33 Vitest tests; and
`tasks-agent-deploy` runs cfn-lint and the template checks.

## Deploying

`deploy/` puts the agent on AWS next to the springboot-angular-tasks stack: the same FastAPI app
on Lambda through the Lambda Web Adapter, a function URL in `RESPONSE_STREAM` mode so events are
not buffered, paused threads in DynamoDB, and the panel on S3, all behind one CloudFront
distribution. The `tasks-agent-deploy` workflow deploys `main` once `TASKS_AGENT_DEPLOY_ROLE_ARN`
is set. Setup, design notes and limits are in [`deploy/DEPLOY.md`](deploy/DEPLOY.md).
