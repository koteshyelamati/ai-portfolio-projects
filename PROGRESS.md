# Progress log

## Active project

**springboot-angular-tasks** — API, Angular board and Flyway/PostgreSQL done (2026-12-17).
Next run: Docker image + AWS deployment.

**rag-chatbot** — ✅ complete (streaming, Docker, deploy guide shipped 2026-12-16). Remaining
roadmap items (pgvector/Chroma, OCR, multi-turn memory) are optional extras.

## Next steps

1. springboot-angular-tasks: multi-stage Dockerfile for the API (non-root, healthcheck) and
   a CI image build + `/actuator/health` smoke test; use ECR Public base images
2. springboot-angular-tasks: docker-compose (API + PostgreSQL + SPA via nginx) for local runs
3. springboot-angular-tasks: AWS deployment guide — API on ECS Fargate (or App Runner) + RDS
   PostgreSQL with `SPRING_PROFILES_ACTIVE=prod`; SPA on S3 + CloudFront with `/api/*` routed
   to the API; set `CORS_ALLOWED_ORIGINS`
4. Optional extras: pagination/search, drag and drop between columns
5. Then start `react-lambda-dashboard/`

## Run history

### 2026-12-17 — task manager Angular SPA + Flyway/PostgreSQL
- Issues: #16 (scaffold + TaskService), #17 (board), #18 (form + API errors), #19 (CI + docs), #20 (Flyway + prod profile)
- PR #21 (frontend): Angular 21 standalone/zoneless app — typed `TaskService`, RFC 7807 →
  field-error mapping, signal `TaskStore`, board with three columns / overdue badges / move /
  delete, reactive create/edit form showing API field errors, CI workflow (npm ci, tests, build),
  README + screenshot. 42 Vitest tests; smoke-tested in Chromium against the real API jar.
  Found and fixed: the form kept the first task's values when Edit was clicked on another card.
  npm 10 crashes on @angular/build's optional peer chain → `frontend/.npmrc` legacy-peer-deps.
- PR #22 (backend): Flyway V1 migration with check constraints and indexes, Hibernate
  `ddl-auto: validate`, `prod` profile (PostgreSQL only, fail-fast, graceful shutdown,
  forwarded headers), `MigrationTest` and a Testcontainers PostgreSQL 16 test (runs in CI).
  24 tests. Verified by hand against a local PostgreSQL 16, which caught that Hikari's
  `connection-timeout` needs milliseconds, not `10s`.
- OPEN_SOURCE_IDEAS.md refreshed (previous picks now claimed): Testcontainers Java #11565, #9530; Testcontainers Python #1137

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
