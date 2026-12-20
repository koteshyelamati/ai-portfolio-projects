# Open-source contribution ideas

Beginner-friendly issues in projects that use my stack. These are notes for picking
something up later — check the issue is still open and unassigned, and read the
project's CONTRIBUTING guide, before starting.

| Project | Issue | Stack | Why it's a good fit |
|---|---|---|---|
| muhkuh2005/notify-proxy | [#88 Admin routes run synchronous DB calls on the event loop](https://github.com/muhkuh2005/notify-proxy/issues/88) | Python, FastAPI, async | Opened ~2026-12-07, no comments or claim shown on 2026-12-20. Same concern as the dashboard's Lambda handlers vs. I/O: move the blocking DB calls off the loop (`def` routes or `run_in_threadpool`), with a test that a slow DB call doesn't stall a concurrent request |
| ukaea/fds | [#379 Migrations fail when the DB password needs escaping](https://github.com/ukaea/fds/issues/379) | Python, FastAPI, Alembic, PostgreSQL | Opened ~2026-12-08, still no comments or claim on 2026-12-20. The same class of bug hit in the task manager (a secret with special characters breaking a config string): URL-encode the password when building the SQLAlchemy URL (or use `URL.create`), with a test using a password containing `@`, `:` and `%` |
| the-momentum/open-wearables | [#2176 Set `concurrency` in the I/O Celery worker](https://github.com/the-momentum/open-wearables/issues/2176) | Python, FastAPI, Celery, Docker | Opened ~2026-12-08, still no comments or claim on 2026-12-20. Small config change with an operational angle (like the Lambda/ECS sizing work here): make worker concurrency configurable via env, document a default for I/O-bound tasks, cover the settings parsing with a test |

_Last reviewed: 2026-12-20 via the goodfirstissue.org FastAPI "good first issue" listing (open, no claim shown). Confirm on GitHub before starting._

## Previously listed

| Issue | Note |
|---|---|
| fastapi/full-stack-fastapi-template #2547 | No longer in the goodfirstissue.org listing on 2026-12-20 and couldn't be re-checked on GitHub; confirm before picking up |
| UKGovernmentBEIS/inspect_ai #7044 | Still listed unclaimed on 2026-12-20 but labelled `deferred`; kept as a backup |
| testcontainers/testcontainers-java #9530 | Maintainer wants a non-breaking proposal first; kept as a backup (not re-checked 2026-12-19) |
| testcontainers/testcontainers-java #11565 | Three contributors have asked to take it, 2026-12-18 |
| testcontainers/testcontainers-python #1137 | The reporter already proposed a fix in PR #1136, 2026-12-18 |
| awspring/spring-cloud-aws #1605 | A contributor offered a PR and the maintainer accepted, 2026-12-17 |
| angular/components #26261 | Two people asked to take it, 2026-12-17 |
| langchain-ai/langchain-google #960 | Two PRs (#1368, #1840) already open, 2026-12-17 |
| awspring/spring-cloud-aws #1144, #1149 | No longer in the project's open "ideal for contribution" list as of 2026-12-16 |
| langchain-ai/docs #6609 | No longer found among open issues as of 2026-12-16 |
