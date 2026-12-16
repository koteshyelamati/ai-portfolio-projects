# Task Manager (Spring Boot + Angular on AWS)

A task board with a Spring Boot 3 REST API and an Angular SPA, designed to run on
AWS. Tasks have a title, description, status (`TODO` → `IN_PROGRESS` → `DONE`),
priority and optional due date; the API flags overdue work and orders the board
so the most urgent tasks come first.

**Status:** 🚧 In progress — backend API done (tests + CI); Angular frontend and AWS deployment next.

| Part | Stack | Status |
|---|---|---|
| [`backend/`](backend/) | Java 21, Spring Boot 3.5, Spring Data JPA, Bean Validation, H2 / PostgreSQL, Actuator | ✅ REST API, 20 tests |
| `frontend/` | Angular (standalone components, signals), Angular Material | 🗓 Next |
| AWS | Elastic Beanstalk or ECS Fargate + RDS PostgreSQL for the API, S3 + CloudFront for the SPA | 🗓 Planned |

## Backend quick start

```bash
cd springboot-angular-tasks/backend
mvn verify                       # compile + 20 tests (H2 in memory, no setup needed)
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

## Design notes

- **Layering:** controller (HTTP + validation) → service (rules, transactions) →
  Spring Data repository. DTO records keep the JPA entity out of the API.
- **Board ordering:** due date (undated last), then priority, then creation
  order. It is applied in the service because enum priorities are stored as
  strings (so SQL would sort them alphabetically) and Hibernate criteria
  queries reject `NULLS LAST`.
- **Testable time:** a `Clock` bean drives the `overdue` flag, so tests pin "today".
- **Concurrency:** `@Version` on `Task` gives optimistic locking; conflicts become `409`.

## Roadmap

- Angular SPA: board view with columns per status, create/edit dialog, overdue badges
- Flyway migrations and a `prod` profile for PostgreSQL
- Dockerfile and AWS deployment (API on ECS Fargate/Elastic Beanstalk + RDS; SPA on S3 + CloudFront)
- Pagination and search
