# Research agent web UI

React 19 + TypeScript + Vite front end for the [research agent API](../README.md).

![Report with numbered, clickable citations](docs/screenshot.png)

- **Ask** a question and watch each graph step arrive live (planner, parallel researchers,
  writer, critic) from `POST /research/stream`.
- **Review the plan** (tick "Let me review the plan"): edit, reorder, remove or add
  sub-questions, then approve. Edits go to `/research/{id}/plan/stream`; if the server rejects
  them (422), its message is shown and the edits stay in the form.
- **Read the report**: `[n]` citations jump to the numbered source; sources the answer doesn't
  cite are marked. Unapproved reports show the reviewer's last objection.
- **Past runs** from `GET /research`, newest first with status and "load more"; open one,
  resume a run that stopped part-way (`/research/{id}/resume/stream`), or delete it.
- The open run is kept in the URL (`?run=<id>`), so a paused or finished run can be reopened
  or shared.

The streaming endpoints are POSTs, which `EventSource` can't send, so `src/api/sse.ts` reads
Server-Sent Events from the `fetch` body (chunk boundaries, CRLF, comments, multi-line data and
split UTF-8 characters are handled and tested). A new action aborts the previous stream.

## Run it

```bash
# terminal 1: the API (from langgraph-research-agent/)
RESEARCH_CHECKPOINT_DB=runs.db uvicorn research_agent.api:create_app --factory --port 8000

# terminal 2: the UI with hot reload; /research and /health are proxied to :8000
cd web && npm ci && npm run dev        # http://localhost:5174
```

Or build it and let FastAPI serve it from the same origin:

```bash
cd web && npm ci && npm run build && cd ..
RESEARCH_WEB_DIR=web/dist RESEARCH_CHECKPOINT_DB=runs.db \
  uvicorn research_agent.api:create_app --factory --port 8000   # http://localhost:8000
```

`API_URL` changes the dev proxy target; `VITE_API_URL` at build time points the UI at an API on
another origin (that API then needs CORS).

## Layout

```text
src/
  api/        typed client (ApiError with FastAPI's detail), SSE parser, response types
  lib/        run reducer (stream events / stored runs → what the page shows), citation parsing
  hooks/      useResearch (start, plan decision, resume, open; aborts stale streams), useRunHistory
  components/ QuestionForm, Timeline, PlanReview, Report, RunHistory
  App.tsx     page layout and ?run= URL state
```

## Tests

```bash
npm run lint && npm run typecheck && npm test && npm run build
```

40 Vitest + Testing Library tests: the SSE parser, the client against a stubbed `fetch`, the
reducer, each component (including the failed-search warning), and the whole page against a scripted fake API (a streamed run,
plan review with a rejected then accepted edit, resume after a failure, a stream that ends
early, opening runs from the URL and history, deleting the open run). CI:
`.github/workflows/research-agent-web.yml`. Checked by hand in Chromium against the real API
serving the build.
