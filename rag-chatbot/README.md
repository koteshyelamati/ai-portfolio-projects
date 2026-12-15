# RAG PDF Chatbot (FastAPI + LangChain)

Upload PDFs, then ask questions and get answers grounded in those documents with
page-level citations. Runs **fully offline** out of the box (local hashing
embeddings + extractive answers), and switches to OpenAI embeddings and a chat
model when `OPENAI_API_KEY` is set.

**Status:** ✅ MVP complete — API, CLI, persistence, tests and CI.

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
| `app/main.py` | FastAPI app factory and endpoints |
| `app/cli.py` | `ingest` / `ask` / `list` commands |

## Quick start

```bash
cd rag-chatbot
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest            # 59 tests, no network needed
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

## CLI

```bash
python -m app.cli ingest docs/*.pdf
python -m app.cli ask "What is the refund policy?"
python -m app.cli list
```

## Configuration

See `.env.example`. Key variables: `RAG_CHUNK_SIZE` (800), `RAG_CHUNK_OVERLAP` (120),
`RAG_TOP_K` (4), `RAG_STORE_PATH` (`data/store.json`, empty = in-memory only),
`OPENAI_API_KEY`, `RAG_CHAT_MODEL`, `RAG_EMBEDDING_MODEL`.

## Design notes

- **Offline-first testing:** tests build PDFs in memory (`tests/pdf_utils.py`) and use
  `FakeListChatModel`, so CI needs no API keys or binary fixtures.
- **Citations:** retrieved chunks are numbered in the prompt so the model can cite `[n]`;
  the API returns the matching source file, page and score for each number.
- **Relevance floor:** results below a minimum similarity are dropped, so unrelated
  questions get an honest "couldn't find" instead of a hallucinated answer.

## Roadmap

- Streaming responses (SSE) for `/chat`
- Swap the JSON store for Chroma/pgvector for larger corpora
- OCR fallback for scanned PDFs
- Dockerfile and AWS deployment (App Runner / Lambda)
