# Progress log

## Active project

**react-lambda-dashboard** — 🚧 in progress (started 2026-12-19). Metrics API (Python Lambda +
HTTP API + DynamoDB, SAM template) and React dashboard are merged with CI; not yet deployed
from CI (no AWS credentials in this repo).

**springboot-angular-tasks** — ✅ complete (2026-12-18).
**rag-chatbot** — ✅ complete (2026-12-16).

## Next steps

1. Dimension filters: `?dimension=region:eu-west-1` on summary/series (filter in the query,
   keep the key design), plus a region picker in the dashboard
2. Deploy: GitHub Actions workflow with an OIDC role → `sam build && sam deploy`, SPA to
   S3 + CloudFront, `AllowedOrigin` wired to the distribution; document the producer IAM policy
3. Small Python producer (`metrics_client`) that signs `POST /events` with SigV4 (botocore),
   batches and retries; auto-refresh toggle in the dashboard; nicer y-axis ticks
4. Then mark the project complete and start `langgraph-research-agent/`

## Run history

### 2026-12-19 — react-lambda-dashboard: metrics API + React dashboard
- Issues: #30 (model + DynamoDB repository), #31 (Lambda handlers), #32 (SAM template), #33 (React app), #34 (CI + READMEs)
- PR #35 (backend): validated `MetricEvent`, gap-filling minute/hour/day aggregation (≤ 2000 points),
  single-table DynamoDB repository (`METRIC#<name>` / `<ts>#<id>`, paginated range `Query`, metric
  registry, TTL), `ingest` / `query` handlers for HTTP API v2 (all-or-nothing batches, field errors,
  hidden 500s), SAM template (IAM-auth ingest, read-only query role, CORS to the dashboard origin,
  PITR, log retention, throttling), sample events, `python -m devserver --seed` (real handlers on
  moto), CI with pytest 3.12/3.13 + cfn-lint. 84 tests. A dev-server test left moto running and
  broke 35 other tests → the mock is now returned so callers stop it.
- PR #36 (frontend): React 19 + TS + Vite — typed client with `ApiError`, range presets limited to
  valid buckets, KPI cards, SVG bar chart with data-table fallback, URL-synced selection, abortable
  `useMetricData`, loading/error/retry/empty states, dark mode, CI (lint, typecheck, test, build).
  30 tests. Browser smoke test against the dev server caught the previous metric's data showing
  under a newly selected metric while it loaded — fixed and covered by a test.
- OPEN_SOURCE_IDEAS.md refreshed: ukaea/fds #379, open-wearables #2176 (full-stack-fastapi-template #2547 still open)

### 2026-12-18 — task manager Docker images and AWS stack
- Issues: #23 (API image), #24 (SPA nginx image), #25 (compose + smoke test), #26 (CloudFormation), #27 (deploy guide + READMEs)
- PR #28 (containers): multi-stage API Dockerfile (layered jar, Temurin 21 JRE Alpine, non-root,
  liveness healthcheck, `MaxRAMPercentage`), SPA image on unprivileged nginx (deep-link fallback,
  immutable caching for hashed assets only, security headers, `/api/` proxy), docker-compose
  (PostgreSQL 16 → API prod profile → web, health-gated), `scripts/smoke-test.sh`, `tasks-docker`
  CI. Verified locally: stack up with `--wait`, smoke test passes, data survives an API restart,
  board renders through nginx in Chromium. Caught: `$host` dropped the published port from
  `Location` headers (now `$http_host`); `favicon.ico` was being cached for a year.
- PR #29 (AWS): `deploy/cloudformation.yml` — RDS with RDS-managed Secrets Manager password,
  Fargate service behind an ALB that 403s without CloudFront's `X-Origin-Verify` header, circuit
  breaker rollback, private S3 + OAC, one CloudFront distribution (`/api/*` uncached → ALB);
  CloudFront Function for deep links (a distribution-wide 404 page would swallow API 404s);
  23 pytest checks + cfn-lint in the `tasks-deploy` workflow; DEPLOY.md. cfn-lint caught the
  unquoted `...:password::` secret reference breaking YAML. Smoke test now waits on `/` and
  `/api/tasks` so it also runs against CloudFront.
- OPEN_SOURCE_IDEAS.md refreshed: full-stack-fastapi-template #2547, inspect_ai #7044, testcontainers-java #9530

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
