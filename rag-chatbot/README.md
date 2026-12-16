# RAG PDF Chatbot (FastAPI + LangChain)

Upload PDFs, then ask questions and get answers grounded in those documents with
page-level citations. Runs **fully offline** out of the box (local hashing
embeddings + extractive answers), and switches to OpenAI embeddings and a chat
model when `OPENAI_API_KEY` is set.

**Status:** ✅ Complete — API with SSE streaming, CLI, persistence, Docker image, tests and CI.

## Architecture

```
PDF upload ─► pypdf (per page) ─► RecursiveCharacterTextSplitter ─► Embeddings ─► InMemoryVectorStore ─► store.json
                                                                                      │
question ─► embed ─► top-k similarity search (min score) ─► numbered context ─► LLM ─┴─► answer + [n] citations
                                                                         └─ no LLM: extractive sentence ranking
```

| Module | Responsibility |
|---|---|
| `app/config.py` | `Settings` loaded from env vars, with validation |
| `app/ingest.py` | PDF → page `Document`s (source + page metadata) → chunks |
| `app/embeddings.py` | `HashingEmbeddings` (offline, deterministic) or `OpenAIEmbeddings` |
| `app/store.py` | Vector store wrapper: replace/delete per source, JSON persistence |
| `app/chain.py` | LCEL chain `prompt | llm | parser`, citations, extractive fallback |
| `app/main.py` | FastAPI app factory, endpoints and SSE formatting |
| `app/cli.py` | `ingest` / `ask` / `list` commands |

## Quick start

```bash
cd rag-chatbot
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest            # 73 tests, no network needed
uvicorn app.main:app --reload
```

Open http://localhost:8000/docs for the interactive Swagger UI.

### Use a real LLM (optional)

```bash
pip install langchain-openai
export OPENAI_API_KEY=sk-...
uvicorn app.main:app --reload     # /health now reports "mode": "llm"
```

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Status, document/chunk counts and answer mode |
| `POST` | `/documents` | Upload a PDF (multipart field `file`, max 20 MB). Re-uploading a file replaces it |
| `GET` | `/documents` | List indexed files with chunk counts |
| `DELETE` | `/documents/{name}` | Remove a file from the index |
| `POST` | `/chat` | `{"question": "..."}` → `{"answer", "citations", "mode"}` |
| `POST` | `/chat/stream` | Same request; answer streamed as Server-Sent Events (see below) |

```bash
curl -F file=@handbook.pdf localhost:8000/documents
curl -H 'content-type: application/json' \
     -d '{"question": "How many vacation days do I get?"}' localhost:8000/chat
```

Example response:

```json
{
  "answer": "Employees receive 20 vacation days per year. [1]",
  "citations": [{"id": 1, "source": "handbook.pdf", "page": 4, "score": 0.62, "snippet": "..."}],
  "mode": "extractive"
}
```

### Streaming (`/chat/stream`)

The response is `text/event-stream` with three event types, in order:

| Event | Data |
|---|---|
| `citations` | `{"mode": "llm" \| "extractive" \| "none", "citations": [...]}` — sent before generation starts |
| `token` | `{"text": "..."}` — one per chunk from the model (a single chunk in extractive mode) |
| `done` | `{}` — or `error` with `{"detail": "..."}` if the model fails mid-stream |

```bash
curl -N -H 'content-type: application/json' \
     -d '{"question": "What is the refund policy?"}' localhost:8000/chat/stream
```

```
event: citations
data: {"mode": "llm", "citations": [{"id": 1, "source": "policy.pdf", "page": 1, ...}]}

event: token
data: {"text": "Refunds are"}

event: token
data: {"text": " issued within 30 days [1]."}

event: done
data: {}
```

## Docker

```bash
docker compose up --build     # http://localhost:8000/docs, index kept in a named volume
```

See [DEPLOY.md](DEPLOY.md) for the image details and AWS App Runner deployment via ECR.

## CLI

```bash
python -m app.cli ingest docs/*.pdf
python -m app.cli ask "What is the refund policy?"
python -m app.cli list
```

## Configuration

See `.env.example`. Key variables: `RAG_CHUNK_SIZE` (800), `RAG_CHUNK_OVERLAP` (120),
`RAG_TOP_K` (4), `RAG_MIN_SCORE` (0.05, minimum cosine similarity for a chunk to count), `RAG_STORE_PATH` (`data/store.json`, empty = in-memory only),
`OPENAI_API_KEY`, `RAG_CHAT_MODEL`, `RAG_EMBEDDING_MODEL`.

## Design notes

- **Offline-first testing:** tests build PDFs in memory (`tests/pdf_utils.py`) and use
  `FakeListChatModel`, so CI needs no API keys or binary fixtures.
- **Citations:** retrieved chunks are numbered in the prompt so the model can cite `[n]`;
  the API returns the matching source file, page and score for each number.
- **Relevance floor:** results below `RAG_MIN_SCORE` are dropped, so unrelated
  questions get an honest "couldn't find" instead of a hallucinated answer.
- **Streaming:** retrieval runs before the stream opens, so clients can render the
  sources immediately while tokens arrive; errors after that point are sent as an
  `error` event because the HTTP status is already committed.

## Roadmap

- ~~Streaming responses (SSE) for `/chat`~~ ✅
- ~~Dockerfile and AWS deployment notes (App Runner)~~ ✅
- Swap the JSON store for Chroma/pgvector for larger corpora
- OCR fallback for scanned PDFs
- Multi-turn chat with conversation memory
