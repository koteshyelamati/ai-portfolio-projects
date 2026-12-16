# Progress log

## Active project

**springboot-angular-tasks** — backend REST API complete (2026-12-16). Next run: Angular frontend.

**rag-chatbot** — ✅ complete (streaming, Docker, deploy guide shipped 2026-12-16). Remaining
roadmap items (pgvector/Chroma, OCR, multi-turn memory) are optional extras.

## Next steps

1. springboot-angular-tasks: scaffold `frontend/` (Angular, standalone components) with a typed
   `TaskService` HTTP client, a board view (TODO / IN_PROGRESS / DONE columns) and create/edit form
   that shows the API's field `errors`; Jest/Karma tests and a CI workflow
2. springboot-angular-tasks: Flyway migrations + `prod` profile for PostgreSQL
3. springboot-angular-tasks: Dockerfile for the API and AWS deployment notes
   (ECS Fargate / Elastic Beanstalk + RDS; SPA on S3 + CloudFront)
4. After that: start `react-lambda-dashboard/`

## Run history

### 2026-12-16 — rag-chatbot streaming + Docker; task manager backend
- Issues: #9 (SSE streaming), #10 (RAG_MIN_SCORE), #11 (Docker + App Runner), #12 (Spring Boot API), #13 (tests/CI/docs)
- PR #14 (rag-chatbot): `RAGChain.stream()`, `POST /chat/stream` SSE endpoint, configurable relevance
  floor, Dockerfile + compose, CI image build + `/health` smoke test, DEPLOY.md (ECR + App Runner).
  73 tests. Image built and run locally (non-root, healthcheck healthy, index persisted to `/data`).
  CI caught that the `# syntax=` directive pulls from Docker Hub (429 rate limit) — removed it and
  switched the base image to the ECR Public mirror.
- PR #15 (springboot-angular-tasks/backend): Spring Boot 3.5 / Java 21 task API — JPA entity with
  optimistic locking, service with overdue flag and board ordering, `/api/tasks` CRUD + status PATCH,
  RFC 7807 errors with per-field validation messages, CORS for the SPA, CI on Java 21. 20 tests;
  smoke-tested the jar with curl. Tests caught that Hibernate criteria queries reject `NULLS LAST`
  and that string-stored enums sort alphabetically, so board ordering moved into the service.
- OPEN_SOURCE_IDEAS.md refreshed (old items no longer open)

### 2026-12-15 — rag-chatbot MVP
- Issues: #1–#6 (scaffold, ingestion, embeddings/store, chain, API, docs)
- PR #7: core library — config, PDF ingestion, hashing embeddings, vector store, RAG chain
- PR #8: FastAPI endpoints, CLI, CI workflow, docs
- 59 passing tests; server smoke-tested with curl (upload → chat with citations)
- Fixed a retrieval bug found by tests: hashing embeddings scored "take" vs "takes" as
  unrelated; added light stemming and raised the default dimension to 1024
- CI caught a missing `numpy` dependency (only installed locally); declared it and
  verified in a clean venv — CI green on Python 3.11, 3.12 and 3.13
