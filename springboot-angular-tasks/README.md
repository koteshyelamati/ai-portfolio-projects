# Task Manager (Spring Boot + Angular on AWS)

A task board with a Spring Boot 3 REST API and an Angular SPA, designed to run on
AWS. Tasks have a title, description, status (`TODO` → `IN_PROGRESS` → `DONE`),
priority and optional due date; the API flags overdue work and orders the board
so the most urgent tasks come first.

**Status:** ✅ Complete — API, Angular board, PostgreSQL migrations, Docker images and an
AWS CloudFormation stack, all tested in CI. The stack is linted and unit-tested but has not
been deployed from CI (that needs AWS credentials); [DEPLOY.md](DEPLOY.md) has the steps.

![Task board](docs/board.png)

| Part | Stack | Status |
|---|---|---|
| [`backend/`](backend/) | Java 21, Spring Boot 3.5, Spring Data JPA, Flyway, Bean Validation, H2 / PostgreSQL, Actuator | ✅ REST API, 24 tests |
| [`frontend/`](frontend/) | Angular 21 (standalone, zoneless, signals), reactive forms, Vitest | ✅ Board + create/edit form, 42 tests |
| Docker | Multi-stage images for API and SPA, docker-compose with PostgreSQL 16, smoke test | ✅ Built and smoke-tested in CI |
| [`deploy/`](deploy/) | CloudFormation: ECS Fargate + ALB, RDS PostgreSQL 16, S3 + CloudFront, Secrets Manager | ✅ Template, cfn-lint + 23 tests; guide in [DEPLOY.md](DEPLOY.md) |

## Run everything with Docker

Needs Docker with Compose v2. Builds both images and starts PostgreSQL 16, the API on
the `prod` profile and the SPA behind nginx:

```bash
cd springboot-angular-tasks
docker compose up --build -d --wait   # http://localhost:8081
./scripts/smoke-test.sh               # create/move/list/delete a task through nginx
docker compose down -v                # stop and drop the database volume
```

| Image | Base | Notes |
|---|---|---|
| `backend/Dockerfile` → `tasks-api` (~130 MB compressed) | Temurin 21 JRE, Alpine | Maven build stage; Spring Boot layered jar so dependency layers are cached; runs as uid 10001; healthcheck on `/actuator/health/liveness`; heap sized from the container limit (`MaxRAMPercentage=75`) |
| `frontend/Dockerfile` → `tasks-web` (~21 MB compressed) | nginx-unprivileged, Alpine | `ng build` stage; deep links fall back to `index.html`; content-hashed assets cached for a year, `index.html` never; `/api/` proxied to `API_UPSTREAM` (default `http://api:8080`); `/healthz` |

Base images are pulled from the ECR Public mirror of the official images
(`public.ecr.aws/docker/library/...`) to avoid Docker Hub rate limits; each Dockerfile
takes a build arg (`MAVEN_IMAGE`, `JRE_IMAGE`, `NODE_IMAGE`, `NGINX_IMAGE`) to override them.
Because the browser only talks to nginx, the API needs no CORS entry in this setup.
The `tasks-docker` CI workflow builds both images and runs the smoke test on every change.

## Deploy to AWS

One CloudFormation stack puts the API on ECS Fargate behind an ALB, the database on RDS
PostgreSQL (password managed by Secrets Manager) and the SPA in a private S3 bucket, all
behind a single CloudFront distribution that routes `/api/*` to the ALB. See
**[DEPLOY.md](DEPLOY.md)** for the architecture, commands, rollouts, cost notes and teardown.

## Backend quick start

```bash
cd springboot-angular-tasks/backend
mvn verify                       # compile + 24 tests (H2 in memory; the PostgreSQL test needs Docker)
mvn spring-boot:run              # http://localhost:8080
```

```bash
curl -i -H 'content-type: application/json' \
     -d '{"title":"Ship task API","priority":"HIGH","dueDate":"2026-12-20"}' \
     localhost:8080/api/tasks
curl -X PATCH -H 'content-type: application/json' -d '{"status":"IN_PROGRESS"}' \
     localhost:8080/api/tasks/1/status
curl 'localhost:8080/api/tasks?overdue=true'
```

## Frontend quick start

Needs Node 22. Start the API first (above), then:

```bash
cd springboot-angular-tasks/frontend
npm ci
npm start                        # http://localhost:4200, /api proxied to :8080
npm test                         # 42 Vitest unit/component tests (jsdom, no browser needed)
npx ng build                     # production build -> dist/frontend/browser
```

What it does:

- **Board** with To do / In progress / Done columns, in the same urgency order as the API
  (due date, then priority, then age), with counts, overdue highlighting and an overdue total
- **Move** cards between neighbouring columns (`PATCH /status`), **delete** with confirmation
- **Create / edit form** that checks the API's limits client-side and, if the API still
  rejects the request, shows its RFC 7807 `errors` under the matching inputs; 409 conflicts,
  404s and network failures appear as a banner

Structure (`src/app/tasks/`):

| File | Role |
|---|---|
| `task.model.ts` | Types mirroring the API DTOs |
| `task.service.ts` | Typed `HttpClient` wrapper; base URL from the `API_BASE_URL` token (default `/api`) |
| `api-error.ts` | Turns `HttpErrorResponse` / problem+json into a message and field errors |
| `task.store.ts` | Signal store: tasks, loading, error, derived columns |
| `board/`, `task-card/`, `task-form/` | Standalone components |

`frontend/.npmrc` sets `legacy-peer-deps`: `@angular/build` declares optional peer
dependencies (Vitest browser providers) that crash npm 10's resolver, and none are needed
for jsdom tests.

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/tasks` | List tasks. Optional `?status=TODO\|IN_PROGRESS\|DONE` and `?overdue=true` |
| `GET` | `/api/tasks/{id}` | One task |
| `POST` | `/api/tasks` | Create (`201` + `Location` header) |
| `PUT` | `/api/tasks/{id}` | Replace all editable fields |
| `PATCH` | `/api/tasks/{id}/status` | `{"status": "DONE"}` — move a card on the board |
| `DELETE` | `/api/tasks/{id}` | Delete (`204`) |
| `GET` | `/actuator/health` | Liveness/readiness for load balancers |

Request body for create/update:

```json
{"title": "required, ≤120 chars", "description": "≤2000 chars",
 "status": "TODO", "priority": "LOW|MEDIUM|HIGH", "dueDate": "2026-12-31"}
```

`status` and `priority` default to `TODO` and `MEDIUM`. Responses add `id`,
`overdue` (due date passed and not `DONE`), `createdAt` and `updatedAt`.

### Errors (RFC 7807)

All errors are `application/problem+json`:

```json
{"type": "about:blank", "title": "Invalid request", "status": 400,
 "detail": "Request validation failed", "instance": "/api/tasks",
 "errors": {"title": "must not be blank"}}
```

| Status | When |
|---|---|
| 400 | Validation failed (`errors` maps field → message) or malformed JSON / unknown enum |
| 404 | Task does not exist (`taskId` property) |
| 409 | Optimistic-lock conflict: the task was changed concurrently |

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | `8080` | HTTP port |
| `DATABASE_URL` | `jdbc:h2:mem:tasks` | JDBC URL, e.g. `jdbc:postgresql://host:5432/tasks` |
| `DATABASE_USERNAME` / `DATABASE_PASSWORD` | `sa` / empty | DB credentials |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:4200` | Comma-separated SPA origins allowed to call `/api/**` |
| `SPRING_PROFILES_ACTIVE` | none | `prod` for PostgreSQL (see below) |
| `DATABASE_POOL_SIZE` | `10` | Hikari pool size (`prod` only) |

### Database and the `prod` profile

The schema is owned by **Flyway** migrations in
`backend/src/main/resources/db/migration` (`V1__create_tasks.sql`: table, status/priority
check constraints, indexes for the status and overdue filters). Hibernate runs with
`ddl-auto: validate`, so if the entity and the migrations drift apart the app refuses to
start rather than altering the database. Schema changes go in a new `V<n>__*.sql` file.

The `prod` profile is for PostgreSQL (e.g. RDS):

```bash
SPRING_PROFILES_ACTIVE=prod \
DATABASE_URL=jdbc:postgresql://localhost:5432/tasks \
DATABASE_USERNAME=tasks DATABASE_PASSWORD=secret \
java -jar target/tasks-api-0.1.0.jar
```

- No H2 fallback: startup fails if any `DATABASE_*` variable is missing
- `flyway clean` disabled; Flyway won't baseline a non-empty schema it didn't create
- Graceful shutdown and `X-Forwarded-*` support for running behind a load balancer

`PostgresProdProfileTest` boots this profile against PostgreSQL 16 with Testcontainers
(image from ECR Public to avoid Docker Hub rate limits) and round-trips a task. It runs in
CI and is skipped on machines without Docker.

## Design notes

- **Layering:** controller (HTTP + validation) → service (rules, transactions) →
  Spring Data repository. DTO records keep the JPA entity out of the API.
- **Board ordering:** due date (undated last), then priority, then creation
  order. It is applied in the service because enum priorities are stored as
  strings (so SQL would sort them alphabetically) and Hibernate criteria
  queries reject `NULLS LAST`.
- **Testable time:** a `Clock` bean drives the `overdue` flag, so tests pin "today".
- **Schema ownership:** Flyway migrations + Hibernate `validate`; `MigrationTest` checks
  nothing is pending and that the database's own check constraints reject bad statuses.
- **Concurrency:** `@Version` on `Task` gives optimistic locking; conflicts become `409`.

## Roadmap

- Deploy pipeline: build/push to ECR and update the stack from GitHub Actions (OIDC role)
- Custom domain with ACM so CloudFront → ALB uses HTTPS
- Pagination and search (API + board filter)
- Drag and drop between columns
