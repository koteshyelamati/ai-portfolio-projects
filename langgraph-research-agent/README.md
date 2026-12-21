# LangGraph research agent

A multi-agent research assistant built with [LangGraph](https://langchain-ai.github.io/langgraph/).
Ask a question; a **planner** breaks it into sub-questions, one **researcher** per sub-question
searches in parallel, a **writer** drafts a cited answer and a **critic** checks it — sending it
back for a rewrite or more searches until it passes or the revision budget runs out.

Runs fully offline by default (deterministic model + bundled corpus), so tests and CI need no
API keys. Switch to OpenAI and Wikipedia/Tavily with environment variables.

```mermaid
graph TD
    START([start]) --> planner
    planner -. "Send × N (parallel)" .-> researcher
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
  draft — rewriting can't add evidence.
- **Fetched pages are untrusted.** Only `http(s)` URLs resolving to public addresses are fetched,
  re-checked on every redirect hop (no `localhost`, `169.254.169.254` or private ranges). Pages are
  capped at 2 MB, stripped to text, chunked on sentence boundaries and only the two chunks most
  relevant to the query are kept. Footnote markers like `[12]` are removed so a copied Wikipedia
  sentence can't introduce citations to sources that don't exist. Every prompt that
  includes source text tells the model it is untrusted data, not instructions; as with any
  web-reading agent, prompt injection is still a risk.
- **Search providers retry politely.** 429/5xx and connection errors are retried up to three times
  with capped backoff, honouring `Retry-After`. Bad API keys are not retried.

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
plan: How does LangGraph compare to CrewAI? | What is LangGraph? | What is CrewAI?
research [0] 'How does LangGraph compare to CrewAI?': 3 source(s)
research [1] 'What is LangGraph?': 3 source(s)
research [2] 'What is CrewAI?': 1 source(s)
draft 1 written (85 words)
review: approved
```

### API

```bash
uvicorn research_agent.api:create_app --factory --port 8000
```

| Endpoint | Description |
|---|---|
| `GET /health` | Status and configured providers |
| `POST /research` | `{"question": "..."}` (3–500 chars) → report, answer, sub-questions, numbered sources (with `cited`), `approved`, `revisions` |
| `POST /research/stream` | Same input; Server-Sent Events: one `node` event per step, then `done` with the full result (or `error`) |

```bash
curl -N -X POST localhost:8000/research/stream \
  -H 'content-type: application/json' -d '{"question": "What is RAG?"}'
```

```text
event: node
id: 0
data: {"node": "planner", "subquestions": ["What is RAG?", "How does RAG work?", "What are the limitations of RAG?"]}

event: node
id: 1
data: {"node": "researcher", "query": "What is RAG?", "query_index": 0, "sources": [...], "summary": "..."}
...
event: done
id: 7
data: {"question": "What is RAG?", "report": "...", "approved": true, "revisions": 1, ...}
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

Invalid values fail at startup with a message naming the variable. See `.env.example`.

## Layout

```text
research_agent/
  config.py   settings from env
  state.py    typed state, Source/Finding/Critique, source reducer
  llm.py      LLM interface: OfflineLLM, ChatModelLLM (any LangChain chat model)
  search.py   OfflineSearch, WikipediaSearch, TavilySearch, retries
  fetch.py    public-address checks, HTML → text, chunking
  nodes.py    planner, researcher, writer, critic, finalize, citation checks
  graph.py    StateGraph wiring
  service.py  results and progress events shared by API and CLI
  api.py      FastAPI app with SSE
  cli.py      command line
```

## Tests

```bash
python -m pytest -q
```

111 tests, all offline: HTTP adapters use `httpx.MockTransport`, graph tests use a scripted
LLM to cover approval, rewrites, broken citations, follow-up research, the revision guard and
search outages. CI runs them on Python 3.11–3.13 (`.github/workflows/research-agent.yml`).

## Next

- Checkpointing (SQLite) so runs can resume, and human approval of the plan before research
- Run history and a small web UI on top of the SSE endpoint
- Evaluation set: questions with expected sources, scored on citation precision
