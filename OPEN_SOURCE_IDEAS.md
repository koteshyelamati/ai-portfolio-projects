# Open-source contribution ideas

Beginner-friendly issues in projects that use my stack. These are notes for picking
something up later — check the issue is still open and unassigned, and read the
project's CONTRIBUTING guide, before starting.

| Project | Issue | Stack | Why it's a good fit |
|---|---|---|---|
| langchain-ai/langchain-aws | [#1620 DynamoDBSaver keeps part of a failed batch](https://github.com/langchain-ai/langchain-aws/issues/1620) | Python, LangGraph checkpointing, AWS DynamoDB | Opened 2026-12-20; re-checked on GitHub 2026-12-22: still open (Backlog), unassigned, no linked PRs; the reporter offered a PR but hasn't claimed it, so ask before starting. Directly combines today's LangGraph work with the dashboard's DynamoDB batch handling: a failed batch write should leave no partial checkpoint (transactional write or cleanup), with a moto test that injects a failure mid-batch |
| langchain-ai/langgraph | [#10250 Postgres checkpointers drop ancestors in delta history](https://github.com/langchain-ai/langgraph/issues/10250) | Python, LangGraph, PostgreSQL | Opened 2026-12-20, no comments on the listing 2026-12-21; couldn't be re-checked 2026-12-22 (fetch limit). This repo's research agent now runs on LangGraph checkpointers (SQLite), so the setup is familiar; reproduce with a short graph run, then fix the history query and cover it with a Testcontainers PostgreSQL test (as in the task manager) |
| aws/aws-sdk-pandas | [#3632 pyarrow backend drops the time zone of Athena timezone-aware timestamps](https://github.com/aws/aws-sdk-pandas/issues/3632) | Python, pyarrow, AWS Athena/Glue | Found 2026-12-24 in goodfirstissue.org's index of the repo (posted 2026-12-11, 1 comment, no assignee shown; still listed that way in the index's 2026-12-24 21:09 UTC copy read 2026-12-25); **not** labelled good-first-issue (the repo's only labelled one, #3173, is claimed), so ask the maintainers first. Same territory as today's s3-glue-pipeline, which stores `timestamp(us, UTC)` columns and checks them against the Glue table: reproduce with `wr.athena.read_sql_query(..., dtype_backend="pyarrow")` on a `timestamp with time zone` column and keep the zone in the Arrow type. Sibling issue #3638 (failed CSV writes leave partial uploads) is a backup |
| aws-samples/dbt-glue | [#673 Case-sensitive column comparison causes false schema change detection](https://github.com/aws-samples/dbt-glue/issues/673) | Python, dbt, AWS Glue (Spark), Glue Data Catalog | Found 2026-12-25 in goodfirstissue.org's index of the repo: open since 2026-03-15, labelled `bug`, no comments and no assignee shown (not labelled good-first-issue, so ask first). Glue Catalog column names are lower-case while Spark keeps the model's case; the fix is a case-insensitive comparison in the adapter's schema-change check, with a unit test of mixed-case columns. Close to today's Glue Spark job, which checks curated files against the catalog schema. Backup in the same repo: #714 (`s3tables` models without `DBT_S3_TABLES_BUCKET`) |
| spring-projects/spring-kafka | [#5061 Share container passes ErrorHandlingDeserializer failures to the listener](https://github.com/spring-projects/spring-kafka/issues/5061) | Java, Spring Kafka, Kafka share groups (KIP-932) | Found 2026-12-26 in ecosyste.ms' issue index: opened ~2026-12-09, no comments and no labels shown (not labelled for contributors, so ask the maintainers first). Right after building spring-kafka-orders' DefaultErrorHandler + DLT path: the share-group container should route a deserialization failure (`ErrorHandlingDeserializer` header) to the error handler instead of invoking the listener with a null value, like the regular container does; test with `EmbeddedKafka` and a poison record. Sibling #5090 (EXPLICIT-mode share listeners commit before a returned `CompletableFuture` completes) is a backup |
| InditexTech/scs-outbox | [#165 Update JDK and Maven versions](https://github.com/InditexTech/scs-outbox/issues/165) | Java, Spring Cloud Stream, transactional outbox, Maven | Found 2026-12-26 in goodfirstissue.org's Java/Spring index: opened 2026-12-10, no comments, no claim shown; labelled `kind/internal` + `priority/high`, so ask whether outside help is welcome. A Spring outbox library, the same pattern as spring-kafka-orders' outbox relay; bump the toolchain and CI matrix, run the build and its tests, and fix whatever the newer JDK breaks |
| ukaea/fds | [#379 Migrations fail when the DB password needs escaping](https://github.com/ukaea/fds/issues/379) | Python, FastAPI, Alembic, PostgreSQL | Opened 2026-12-08; re-checked on GitHub 2026-12-21: still unassigned, no comments or linked PRs (couldn't be re-checked 2026-12-22, fetch limit). URL-encode the password when building the SQLAlchemy URL (or use `URL.create`), with a test using a password containing `@`, `:` and `%` |

_Last reviewed: 2026-12-26. Added spring-kafka #5061 and scs-outbox #165 (both found through issue indexes, neither re-checked on GitHub directly). Earlier rows are as last confirmed: aws-sdk-pandas #3632 and dbt-glue #673 on 2026-12-25, langchain-aws #1620 on 2026-12-22, langgraph #10250 and fds #379 on 2026-12-21. Confirm on GitHub and read each project's CONTRIBUTING guide before starting._

## Previously listed

| Issue | Note |
|---|---|
| c2siorg/dataloom #880 | Re-checked 2026-12-24: still open and unassigned, but its author has a tested fix on a fork and asked to open the PR, so it's taken |
| langchain-ai/langgraph #7644 (SQLite `delete_for_runs`) | Found 2026-12-22 via the LangChain forum; its author asked to be assigned in May and is waiting on maintainers, so not listed as available. Relevant to this repo's run history work |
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
