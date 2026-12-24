# LangGraph research agent

A multi-agent research assistant built with [LangGraph](https://langchain-ai.github.io/langgraph/).
Ask a question; a **planner** breaks it into sub-questions, one **researcher** per sub-question
searches in parallel, a **writer** drafts a cited answer and a **critic** checks it — sending it
back for a rewrite or more searches until it passes or the revision budget runs out.

Runs are checkpointed (SQLite or in memory), so a run can **pause for a person to approve or edit
the plan** and can be **resumed after a crash** from its last completed step.

Runs fully offline by default (deterministic model + bundled corpus), so tests and CI need no
API keys. Switch to OpenAI and Wikipedia/Tavily with environment variables.

```mermaid
graph TD
    START([start]) --> planner
    planner --> review_plan
    review_plan -. "interrupt: approve / edit (optional)" .-> review_plan
    review_plan -. "Send × N (parallel)" .-> researcher
    researcher --> writer
    writer --> critic
    critic -. "rewrite" .-> writer
    critic -. "follow-up searches" .-> researcher
    critic -. "approved / budget spent / no sources" .-> finalize
    finalize --> END([end])
```

## How it works

| Node | Does | Notes |
|---|---|---|
| `planner` | Splits the question into ≤ `RESEARCH_MAX_SUBQUESTIONS` queries | Cleans and de-duplicates; falls back to the question itself |
| `review_plan` | Pauses with `interrupt()` for approval or edits, when the run asks for it | Separate from the planner so resuming re-runs only this cheap node, not the LLM call; edits are cleaned and capped like the planner's output |
| `researcher` | Searches one query, optionally reads the pages, summarizes | Fanned out with `Send`; search errors become a finding instead of failing the run |
| `writer` | Drafts the answer with `[n]` citations | Gets the critic's feedback on rewrites |
| `critic` | Mechanical citation check, then an LLM review | Unknown `[n]` or uncited paragraphs go straight back to the writer without an LLM call; the review can ask for follow-up searches |
| `finalize` | Appends a numbered source list (cited sources only) | Adds a note if the critic was never satisfied |

Things worth knowing:

- **Stable citations.** Parallel researchers finish in any order. The `sources` reducer
  de-duplicates by normalised URL and orders by (sub-question, rank), so `[3]` means the same
  source whichever researcher returned first.
- **The loop always ends.** `RESEARCH_MAX_REVISIONS=2` allows the first draft plus two rewrites;
  a recursion limit derived from it is a backstop. With no sources at all the run stops after one
  draft — rewriting can't add evidence — and a rewrite that comes back unchanged stops the loop
  unless the critic asked for new searches.
- **Fetched pages are untrusted.** Only `http(s)` URLs resolving to public addresses are fetched,
  re-checked on every redirect hop (no `localhost`, `169.254.169.254` or private ranges). Pages are
  capped at 2 MB, stripped to text, chunked on sentence boundaries and only the two chunks most
  relevant to the query are kept. Footnote markers like `[12]` are removed so a copied Wikipedia
  sentence can't introduce citations to sources that don't exist. Every prompt that
  includes source text tells the model it is untrusted data, not instructions; as with any
  web-reading agent, prompt injection is still a risk.
- **Runs are threads.** Each run's id is the checkpointer's `thread_id`, and every step is saved
  (`RESEARCH_CHECKPOINT_DB` for a SQLite file, in memory otherwise). A run is `awaiting_plan`,
  `running`, `interrupted` (stopped part-way, e.g. the model API failed or the process died) or
  `done`. Resuming an interrupted run continues from the last completed step: planning and finished
  research aren't redone. A per-process registry stops two requests driving the same run; with
  several workers, route a run's requests to one of them. The state's pydantic models are
  registered with the checkpoint serializer, which LangGraph 1.3 requires to read them back
  without warnings.
- **History reads the index, not the blobs.** `GET /research` lists threads straight from the
  checkpoint store (one grouped SQL query on SQLite) and takes created/updated times from the
  uuid6 checkpoint ids, so listing doesn't deserialize every saved step. Pages are newest first
  and the cursor is the last row's newest checkpoint id. `RESEARCH_RUN_RETENTION_DAYS` deletes runs
  idle longer than that when the API starts (or on demand with `--prune-runs`); a run this process
  is executing is never deleted.
- **Search providers are polite.** At most `RESEARCH_SEARCH_CONCURRENCY` searches (default 2) are
  in flight per process, however many researchers run in parallel; a slot is held through
  retries. 429/5xx, connection errors and MediaWiki's HTTP-200 `search-too-busy` replies are
  retried up to three times with capped backoff, honouring `Retry-After`. Bad API keys are not
  retried.

## Run it

```bash
cd langgraph-research-agent
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

# CLI (offline)
python -m research_agent "How does LangGraph compare to CrewAI?" --stream
python -m research_agent "What is RAG?" --json

# Real search, no key needed
RESEARCH_SEARCH=wikipedia RESEARCH_FETCH_PAGES=true python -m research_agent "What is retrieval-augmented generation?"

# Real model
pip install langchain-openai
RESEARCH_LLM=openai OPENAI_API_KEY=sk-... RESEARCH_SEARCH=tavily TAVILY_API_KEY=tvly-... \
  python -m research_agent "What are the trade-offs of multi-agent LLM systems?"
```

`--stream` prints each step to stderr and the report to stdout, e.g.:

```text
run: 5d0c7c0f6b3a4c1e9d7e2f8a1b4c6d90
plan: How does LangGraph compare to CrewAI? | What is LangGraph? | What is CrewAI?
research [0] 'How does LangGraph compare to CrewAI?': 3 source(s)
research [1] 'What is LangGraph?': 3 source(s)
research [2] 'What is CrewAI?': 1 source(s)
draft 1 written (85 words)
review: approved
```

Review the plan before any searching, and resume runs from a SQLite file:

```bash
python -m research_agent "What is RAG?" --review-plan --checkpoint-db runs.db
# Proposed sub-questions:
#   1. What is RAG?
#   2. How does RAG work?
#   3. What are the limitations of RAG?
# Press Enter to approve, or type replacements separated by '|': What is RAG? | What are vector databases?

python -m research_agent --resume 5d0c7c0f6b3a4c1e9d7e2f8a1b4c6d90 --checkpoint-db runs.db
```

A run that fails part-way prints the `--resume` command (when a checkpoint file is in use).

Stored runs can be listed, deleted and pruned:

```bash
python -m research_agent --list-runs 5 --checkpoint-db runs.db
# 1cfbc260eb48458bb9d1fdaa4b8149f1  awaiting_plan  2026-12-23 20:48  How does LangGraph checkpointing work?
# 42401f33198446369a7dd7b2ebd1d103  done           2026-12-23 20:47  What is RAG?
python -m research_agent --delete-run 1cfbc260eb48458bb9d1fdaa4b8149f1 --checkpoint-db runs.db
python -m research_agent --prune-runs 30 --checkpoint-db runs.db   # runs idle for 30+ days
```

### Web UI

A React page over the streaming API: live progress, plan review, a report with clickable
citations and the run history. See [web/README.md](web/README.md).

![Research agent web UI](web/docs/screenshot.png)

```bash
cd web && npm ci && npm run build && cd ..
RESEARCH_WEB_DIR=web/dist RESEARCH_CHECKPOINT_DB=runs.db \
  uvicorn research_agent.api:create_app --factory --port 8000   # UI at http://localhost:8000
```

### API

```bash
uvicorn research_agent.api:create_app --factory --port 8000
```

| Endpoint | Description |
|---|---|
| `GET /health` | Status and configured providers |
| `POST /research` | `{"question": "...", "review_plan": false}` (question 3–500 chars; `review_plan` defaults to `RESEARCH_REVIEW_PLAN`) → a run: `{run_id, status, question, subquestions, result}`; `result` (report, answer, numbered sources with `cited`, `approved`, `revisions`, `search_failures`) is set once `status` is `done` |
| `POST /research/stream` | Same input; Server-Sent Events: `run` (the id), one `node` event per step, then `done` with the result, `plan` if the run paused for review, or `error` |
| `GET /research?limit=20&cursor=…` | Run history, newest first: `{runs: [{run_id, status, question, created_at, updated_at, approved}], next_cursor}`; `limit` 1–100; pass `next_cursor` back as `cursor` for the next page (422 for anything else) |
| `GET /research/{run_id}` | The run's status (and result when done); 404 for unknown ids |
| `DELETE /research/{run_id}` | Delete the run and its checkpoints: 204; 404 unknown, 409 while it is running |
| `POST /research/{run_id}/plan` | `{"approve": true}` or `{"subquestions": ["...", "..."]}` → continues the run and returns it; 409 unless the run is `awaiting_plan`, 422 for an empty or invalid plan (the run stays paused) |
| `POST /research/{run_id}/plan/stream` | Same, streamed as SSE; errors are returned as HTTP statuses before the stream starts |
| `POST /research/{run_id}/resume` | Continue an `interrupted` run from its last checkpoint; 409 otherwise |
| `POST /research/{run_id}/resume/stream` | Same, streamed as SSE (404/409 before the stream starts) |

```bash
curl -N -X POST localhost:8000/research/stream \
  -H 'content-type: application/json' -d '{"question": "What is RAG?"}'
```

```text
event: run
id: 0
data: {"run_id": "b4dff1f2e29c4fd5ac17e2e7dfe83136"}

event: node
id: 1
data: {"node": "planner", "subquestions": ["What is RAG?", "How does RAG work?", "What are the limitations of RAG?"]}

event: node
id: 2
data: {"node": "researcher", "query": "What is RAG?", "query_index": 0, "sources": [...], "summary": "..."}
...
event: done
id: 8
data: {"question": "What is RAG?", "report": "...", "approved": true, "revisions": 1, ...}
```

With plan review, the stream stops at a `plan` event; send the decision to continue:

```bash
curl -s -X POST localhost:8000/research -H 'content-type: application/json' \
  -d '{"question": "How does LangGraph compare to CrewAI?", "review_plan": true}'
# {"run_id": "b4df…", "status": "awaiting_plan", "subquestions": [...], "result": null}

curl -N -X POST localhost:8000/research/b4df…/plan/stream -H 'content-type: application/json' \
  -d '{"subquestions": ["What is LangGraph?", "What is CrewAI?"]}'
```

Internal errors return a generic 500 (or a final `error` event once streaming has started) and
are logged server-side.

## Configuration

| Variable | Default | |
|---|---|---|
| `RESEARCH_LLM` | `offline` | `offline` or `openai` (needs `OPENAI_API_KEY` and `langchain-openai`) |
| `RESEARCH_CHAT_MODEL` | `gpt-4o-mini` | Model name for `openai` |
| `RESEARCH_SEARCH` | `offline` | `offline` (bundled corpus), `wikipedia` (no key), `tavily` (needs `TAVILY_API_KEY`) |
| `RESEARCH_MAX_SUBQUESTIONS` | `3` | 1–8 |
| `RESEARCH_RESULTS_PER_QUERY` | `3` | 1–10 |
| `RESEARCH_MAX_REVISIONS` | `2` | 0–5 rewrites after the first draft |
| `RESEARCH_FETCH_PAGES` | `false` | Read result pages instead of using snippets |
| `RESEARCH_SEARCH_CONCURRENCY` | `2` | 1–8 searches in flight at once per process (Wikipedia/Tavily) |
| `RESEARCH_CHECKPOINT_DB` | _(unset)_ | SQLite file for run checkpoints (created on first use); unset keeps runs in memory: lost on restart, and the API keeps every run until then, so set it for a long-running server |
| `RESEARCH_REVIEW_PLAN` | `false` | Default for runs that don't set `review_plan`: pause after planning for approval |
| `RESEARCH_WEB_DIR` | _(unset)_ | Built web UI (`web/dist`) to serve at `/`; API routes take precedence; startup fails if it has no `index.html` |
| `RESEARCH_RUN_RETENTION_DAYS` | _(unset)_ | 1–3650: when the API starts, delete runs not updated in that many days; unset keeps runs forever |

Invalid values fail at startup with a message naming the variable. See `.env.example`.

## Evaluation

`evals/questions.json` labels questions with the sources a good answer must cite
(`expected_urls`) and relevant extras that are fine to cite (`acceptable_urls`).

```bash
python -m research_agent.evaluate            # table; exit 1 below the thresholds
python -m research_agent.evaluate --json --min-precision 0.9 --min-recall 0.9
```

```text
case                 precision  recall  approved  revisions
rag-basics                1.00    1.00       yes          1
langgraph-vs-crewai       1.00    1.00       yes          1
...
mean                      1.00    1.00     100%       1.00
PASS (needs precision >= 0.80, recall >= 0.80, no errors)
```

Per question, precision is the share of cited sources that are expected or acceptable and recall
the share of expected sources that were cited; the means are macro averages, and citing nothing
scores 0. Misses are listed under each row (`missing:` / `unexpected:`). It uses the agent's normal
settings, so the same command scores a real model, though the labels point at the offline corpus.

### Live evaluation

`evals/live_questions.json` labels six questions with canonical English Wikipedia article URLs.
`--live` scores them against live Wikipedia search with page fetching (keeping whichever LLM is
configured). It is run on demand, not in CI:

```bash
RESEARCH_SEARCH_CONCURRENCY=1 python -m research_agent.evaluate --live --pause 45
python -m research_agent.evaluate --live --case sse --case llm   # rerun selected questions
```

Free Wikipedia search often answers bursts with HTTP 429 or `search-too-busy`. Every result now
lists its failed searches (`search_failures`; the CLI warns on stderr and the web UI shows them
above the report), and in live mode a question with any failed search is reported as
**incomplete** and left out of the means instead of dragging them to zero. Exit codes: 0 pass,
1 below the thresholds (live defaults: precision 0.5, recall 0.7) or a question raised, 2 bad
case file, 3 inconclusive (nothing could be scored). `--pause` spaces questions out (5 s by
default in live mode).

Run on 2026-12-24 from a rate-limited cloud environment, offline LLM (some search-failure lines trimmed):

```text
case              precision  recall  approved  revisions
rag                    1.00    1.00       yes          1
prompt-injection       1.00    1.00       yes          1
sse                    0.50    1.00       yes          1
                  incomplete: searches failed, not counted
                  search failed: What are common use cases for server-sent events?: Wikipedia error: Search is currently too busy. ...
                  unexpected: https://en.wikipedia.org/wiki/HTTP_cookie
vector-database        1.00    1.00       yes          1
                  incomplete: searches failed, not counted
llm                    1.00    1.00       yes          1
                  incomplete: searches failed, not counted
websocket              0.00    0.00        no          2
                  incomplete: searches failed, not counted
mean                   1.00    1.00     100%       1.00
PASS (needs precision >= 0.50, recall >= 0.70, no errors)
scored 2 of 6; 4 incomplete
```

The first live run (before the fix below) found the agent never citing the Server-sent events
article for "How do server-sent events work?": MediaWiki full-text search matched the question
words ("how", "do", "work") and ranked HTTP cookie / web server pages first. Wikipedia queries
now use the question's content words (`server-sent events`), and the article is found and cited.

The first run scored precision 0.96 and recall 0.94 and pointed at two offline-model bugs: plans
like "How does vector databases support RAG work?" (so the RAG page was never cited) and a
summary that cited the LangChain page for "prompt injection" because of the words "prompt
templates". Both are fixed, and CI now fails if either score drops below 0.95.

## Layout

```text
research_agent/
  config.py   settings from env
  checkpoint.py  SQLite / in-memory checkpointers with the state types registered
  history.py  run index, paging, retention straight from the checkpoint store
  state.py    typed state, Source/Finding/Critique, source reducer
  llm.py      LLM interface: OfflineLLM, ChatModelLLM (any LangChain chat model)
  search.py   OfflineSearch, WikipediaSearch, TavilySearch, retries
  fetch.py    public-address checks, HTML → text, chunking
  nodes.py    planner, review_plan, researcher, writer, critic, finalize, citation checks
  graph.py    StateGraph wiring
  service.py  run lifecycle (start, status, history, plan decisions, resume, delete, prune) and progress events
  api.py      FastAPI app with SSE
  cli.py      command line
  evaluate.py citation precision/recall over evals/questions.json (offline) or evals/live_questions.json (--live)
web/          React + TypeScript UI (see web/README.md)
```

## Tests

```bash
python -m pytest -q
```

212 tests, all offline: HTTP adapters use `httpx.MockTransport`, graph tests use a scripted
LLM to cover approval, rewrites, broken citations, follow-up research, the revision guard and
search outages; run tests cover plan review, a run surviving a new SQLite connection, and
resuming after a mid-run failure without redoing research, run history paging and pruning on
in-memory, SQLite and generic checkpointers, and the search concurrency cap. CI
runs them, plus the citation evaluation, on Python 3.11–3.13 (`.github/workflows/research-agent.yml`);
the web UI has its own 40 tests and workflow (`research-agent-web.yml`).

## Status

Complete. Possible follow-ups: show live progress when reopening a run that is running in
another tab (poll `GET /research/{id}`), a Playwright smoke test in CI against uvicorn serving
the build, and a larger live evaluation set once a search API without tight rate limits is
configured (Tavily).
