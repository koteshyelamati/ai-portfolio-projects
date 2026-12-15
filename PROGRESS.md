# Progress log

## Active project

**rag-chatbot** — MVP complete (2026-12-15). Next run: either add the roadmap
items below or start **springboot-angular-tasks**.

## Next steps

1. rag-chatbot: streaming `/chat` via SSE
2. rag-chatbot: Dockerfile + deployment notes (AWS App Runner)
3. rag-chatbot: optional Chroma backend behind the `DocumentStore` interface
4. Start `springboot-angular-tasks/` (Spring Boot 3 REST API + Angular SPA, AWS deployment)

## Run history

### 2026-12-15 — rag-chatbot MVP
- Issues: #1–#6 (scaffold, ingestion, embeddings/store, chain, API, docs)
- PR #7: core library — config, PDF ingestion, hashing embeddings, vector store, RAG chain
- PR #8: FastAPI endpoints, CLI, CI workflow, docs
- 59 passing tests; server smoke-tested with curl (upload → chat with citations)
- Fixed a retrieval bug found by tests: hashing embeddings scored "take" vs "takes" as
  unrelated; added light stemming and raised the default dimension to 1024
- CI caught a missing `numpy` dependency (only installed locally); declared it and
  verified in a clean venv — CI green on Python 3.11, 3.12 and 3.13
