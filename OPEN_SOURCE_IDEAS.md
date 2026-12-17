# Open-source contribution ideas

Beginner-friendly issues in projects that use my stack. These are notes for picking
something up later — check the issue is still open and unassigned, and read the
project's CONTRIBUTING guide, before starting.

| Project | Issue | Stack | Why it's a good fit |
|---|---|---|---|
| testcontainers/testcontainers-java | [#11565 Underlying NullPointerException in ContainerLessJdbcDelegate when using ScriptUtils](https://github.com/testcontainers/testcontainers-java/issues/11565) | Java, JDBC, Testcontainers | `good first issue`; an earlier claim lapsed with no PR. The task manager now runs Testcontainers + PostgreSQL tests, so the JDBC init-script path is familiar ground: reproduce with a failing unit test, then surface the real SQL error instead of the NPE |
| testcontainers/testcontainers-java | [#9530 setCommand should allow space escaping](https://github.com/testcontainers/testcontainers-java/issues/9530) | Java, Testcontainers | `good first issue`, unclaimed, small scope: parse quoted/escaped arguments in `GenericContainer.setCommand(String)` and cover the cases with parameterised tests |
| testcontainers/testcontainers-python | [#1137 LogMessageWaitStrategy argument 'times' does not affect wait logic](https://github.com/testcontainers/testcontainers-python/issues/1137) | Python, pytest, Docker | `good first issue`, no claim yet; a contained Python bug fix (count matching log lines before returning) with a clear test to write |

_Last reviewed: 2026-12-17 via goodfirstissue.org listings (open, no active claim shown)._

## Previously listed

| Issue | Note |
|---|---|
| awspring/spring-cloud-aws #1605 | A contributor offered a PR and the maintainer accepted, 2026-12-17 |
| angular/components #26261 | Two people asked to take it, 2026-12-17 |
| langchain-ai/langchain-google #960 | Two PRs (#1368, #1840) already open, 2026-12-17 |
| awspring/spring-cloud-aws #1144, #1149 | No longer in the project's open "ideal for contribution" list as of 2026-12-16 |
| langchain-ai/docs #6609 | No longer found among open issues as of 2026-12-16 |
