# Open-source contribution ideas

Beginner-friendly issues in projects that use my stack. These are notes for picking
something up later — check the issue is still open and unassigned, and read the
project's CONTRIBUTING guide, before starting.

| Project | Issue | Stack | Why it's a good fit |
|---|---|---|---|
| fastapi/full-stack-fastapi-template | [#2547 Update Traefik to 3.8 and pin the Adminer image](https://github.com/fastapi/full-stack-fastapi-template/issues/2547) | Docker Compose, Traefik, FastAPI | Opened 2026-12-06, no comments or assignee. Same work as this repo's compose stack (pinned base images, health-gated services): bump Traefik off the end-of-life 3.7 line in both compose files and pin Adminer to a reviewed tag instead of `latest`, then check `docker compose up` still routes |
| UKGovernmentBEIS/inspect_ai | [#7044 inspect view returns 500 for a non-integer header-only or last_eval_time](https://github.com/UKGovernmentBEIS/inspect_ai/issues/7044) | Python, FastAPI-style server, LLM evals | Opened 2026-12-06, unclaimed. Input validation that should return 400 instead of 500 — the same RFC 7807-style error handling done in the task API; write failing tests for `abc` / `1.5` / empty values first, then parse in the routes. Labelled `deferred`, so ask before starting |
| testcontainers/testcontainers-java | [#9530 setCommand should allow space escaping](https://github.com/testcontainers/testcontainers-java/issues/9530) | Java, Testcontainers | Still unclaimed. A maintainer will accept it only if it is non-breaking, so propose the escaping rule in a comment before coding; cover it with parameterised tests |

_Last reviewed: 2026-12-18 via goodfirstissue.org listings and the issue pages (open, no claim shown)._

## Previously listed

| Issue | Note |
|---|---|
| testcontainers/testcontainers-java #11565 | Three contributors have asked to take it, 2026-12-18 |
| testcontainers/testcontainers-python #1137 | The reporter already proposed a fix in PR #1136, 2026-12-18 |
| awspring/spring-cloud-aws #1605 | A contributor offered a PR and the maintainer accepted, 2026-12-17 |
| angular/components #26261 | Two people asked to take it, 2026-12-17 |
| langchain-ai/langchain-google #960 | Two PRs (#1368, #1840) already open, 2026-12-17 |
| awspring/spring-cloud-aws #1144, #1149 | No longer in the project's open "ideal for contribution" list as of 2026-12-16 |
| langchain-ai/docs #6609 | No longer found among open issues as of 2026-12-16 |
