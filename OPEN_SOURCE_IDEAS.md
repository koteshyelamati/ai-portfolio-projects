# Open-source contribution ideas

Beginner-friendly issues in projects that use my stack. These are notes for picking
something up later — check the issue is still open and unassigned, and read the
project's CONTRIBUTING guide, before starting.

| Project | Issue | Stack | Why it's a good fit |
|---|---|---|---|
| langchain-ai/langchain-aws | [#1620 DynamoDBSaver keeps part of a failed batch](https://github.com/langchain-ai/langchain-aws/issues/1620) | Python, LangGraph checkpointing, AWS DynamoDB | Opened 2026-12-20, no comments on the goodfirstissue.org listing 2026-12-21. Directly combines today's LangGraph work with the dashboard's DynamoDB batch handling: a failed batch write should leave no partial checkpoint (transactional write or cleanup), with a moto test that injects a failure mid-batch |
| langchain-ai/langgraph | [#10250 Postgres checkpointers drop ancestors in delta history](https://github.com/langchain-ai/langgraph/issues/10250) | Python, LangGraph, PostgreSQL | Opened 2026-12-20, no comments on the listing 2026-12-21. Checkpointing is next on this repo's research-agent roadmap; reproduce with a short graph run, then fix the history query and cover it with a Testcontainers PostgreSQL test (as in the task manager) |
| ukaea/fds | [#379 Migrations fail when the DB password needs escaping](https://github.com/ukaea/fds/issues/379) | Python, FastAPI, Alembic, PostgreSQL | Opened 2026-12-08; re-checked on GitHub 2026-12-21: still unassigned, no comments or linked PRs. URL-encode the password when building the SQLAlchemy URL (or use `URL.create`), with a test using a password containing `@`, `:` and `%` |

_Last reviewed: 2026-12-21 via the goodfirstissue.org langchain-ai listing (titles shortened there) and GitHub for fds #379. Confirm on GitHub and read each project's CONTRIBUTING guide before starting._

## Previously listed

| Issue | Note |
|---|---|
| muhkuh2005/notify-proxy #88 | Unclaimed on 2026-12-20; couldn't be re-checked on 2026-12-21 (fetch limit), still a good FastAPI backup |
| the-momentum/open-wearables #2176 | Unclaimed on 2026-12-20; couldn't be re-checked on 2026-12-21 (fetch limit), backup |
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
