# AI Portfolio Projects

Hands-on projects across Python, AI/LLM tooling (LangChain, LangGraph, RAG),
Java Spring Boot, Angular, React and AWS. Each project lives in its own folder
with its own README, tests and CI.

| Project | Stack | Description | Status |
|---|---|---|---|
| [rag-chatbot](rag-chatbot/) | Python, FastAPI, LangChain, pypdf, Docker | Chat with your PDFs: upload documents, ask questions, get cited answers (streamed over SSE). Works offline or with OpenAI; Docker image + App Runner deploy guide. | ✅ Complete |
| [springboot-angular-tasks](springboot-angular-tasks/) | Java 21, Spring Boot 3, JPA, Flyway, PostgreSQL, Angular 21, Docker, AWS (ECS, RDS, CloudFront, CloudFormation) | Task board: REST API with validation, RFC 7807 errors and overdue tracking, plus an Angular SPA (signals, reactive forms) that shows API field errors inline; Flyway-managed PostgreSQL schema; Docker Compose stack with an end-to-end smoke test; CloudFormation for ECS Fargate + RDS + S3/CloudFront | ✅ Complete |
| [react-lambda-dashboard](react-lambda-dashboard/) | Python, AWS Lambda, API Gateway HTTP API, DynamoDB, AWS SAM, React 19, TypeScript, Vite, CloudFront, GitHub Actions OIDC | Serverless metrics dashboard: SigV4-signed ingestion with a Python producer client, DynamoDB time-range queries with gap-filled buckets and dimension filters, React dashboard with KPIs, chart, region picker, auto-refresh and shareable URL state; S3 + CloudFront hosting and an OIDC deploy workflow | ✅ Complete |
| [langgraph-research-agent](langgraph-research-agent/) | Python, LangGraph, LangChain, FastAPI, SSE, SQLite, httpx, React 19, TypeScript, Vite | Multi-agent research assistant: planner → optional human plan review (`interrupt()`) → parallel researchers (`Send`) → writer → critic loop with mechanical citation checks; SQLite-checkpointed runs that can be paused, resumed, listed, deleted and pruned; Wikipedia/Tavily search with a concurrency cap and safe page fetching; FastAPI SSE API, CLI, a React UI with live progress, plan editing, clickable citations and run history; citation precision/recall evaluation offline in CI and against live Wikipedia (rate-limited searches reported as incomplete) | ✅ Complete |
| [s3-glue-pipeline](s3-glue-pipeline/) | Python, AWS S3, AWS Glue (Python shell + Spark 5.0), PySpark, Glue Data Catalog, Athena, PyArrow/Parquet, CloudFormation, EventBridge, SNS, GitHub Actions OIDC | Batch pipeline for order CSVs: row validation with quarantined rejects and reasons, a reject-ratio guard that leaves curated data untouched, latest-version de-duplication and idempotent upserts into `dt=` Parquet partitions, orders moved between days via a sharded `order_id → dt` index, run manifests with a data-quality summary, an Athena row-count check; a Glue Spark version of the job tested row-for-row against the shell job; CloudFormation (jobs, trigger, partition-projected table, failure alerts, checks workgroup) and an OIDC deploy workflow; moto-backed tests and demo | ✅ Complete |
| [spring-kafka-orders](spring-kafka-orders/) | Java 21, Spring Boot 3, Spring Kafka, JPA, Flyway, PostgreSQL, Kafka (KRaft), Micrometer/Prometheus, Testcontainers, Docker Compose | Event-driven order service: REST API with Idempotency-Key replay, transactional outbox relayed to Kafka in order (mark-after-ack, row locks across relay instances), idempotent payment consumer with retries and a dead-letter topic, at-most-once DLT replay behind a bearer token, an order projection that drops stale snapshots by version, batched housekeeping, Prometheus meters for outbox lag and DLT volume; embedded-Kafka and PostgreSQL tests, Docker-free local runner, Compose smoke test in CI | 🚧 In progress (day 2 of 3) |

## Repo conventions

- One top-level folder per project
- Work happens on feature branches, tracked by GitHub issues and merged via PRs
- Every project ships with tests that run in CI
- [PROGRESS.md](PROGRESS.md) tracks where work left off; [OPEN_SOURCE_IDEAS.md](OPEN_SOURCE_IDEAS.md) lists upstream issues worth contributing to
