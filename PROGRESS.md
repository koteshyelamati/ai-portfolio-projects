# Progress log

## Active project

**spring-ai-support-bot** (started 2027-01-01, day 2 done). A support bot for the task board on
Spring Boot 3.5 and Spring AI 1.1: RAG over six Markdown help articles with checked `[n]`
citations, plus Spring AI `@Tool` methods that list, show, create, move and delete tasks on
springboot-angular-tasks (deletes wait for `POST /api/actions/{id}/confirm`). Rule-based
routing between answers and actions, offline embedding, answer and tool-calling models (no
API key needed), OpenAI behind the `openai` profile, and two evals in CI (33 questions, 23
board cases). 145 tests. See `spring-ai-support-bot/README.md`.

### Finished projects

**tasks-agent**: ✅ complete (2026-12-29 → 2026-12-31). A LangChain tool-calling agent (Python,
LangGraph, FastAPI, React) over the springboot-angular-tasks REST API:
- a typed client, six tools and a LangGraph loop that asks before a delete (`interrupt()` + a
  checkpointer); pauses expire after 15 min, and DynamoDB holds them on Lambda
- `/chat`, `/chat/stream` and `/chat/{id}/confirm[/stream]` over SSE, a CLI and a React 19 panel
- an offline rule-based model and a 26-request eval (26/26)
- AWS: Lambda through the Lambda Web Adapter, a streaming function URL behind CloudFront with
  an origin secret, the panel on S3, and an OIDC deploy workflow with a smoke test. The deploy
  is skipped until `TASKS_AGENT_DEPLOY_ROLE_ARN` is set (see `tasks-agent/deploy/DEPLOY.md`).
- 159 pytest + 16 deploy checks + 33 Vitest tests.

**spring-kafka-orders**: ✅ complete (2026-12-26 → 2026-12-28). Event-driven order service
(Spring Boot 3.5 / Java 21): REST API with Idempotency-Key, transactional outbox → Kafka relay,
idempotent payment consumer with retries + DLT, order projection, DLT replay, housekeeping,
Prometheus/CloudWatch metrics. On AWS: ECS Fargate + MSK Serverless (IAM) + RDS. The deploy
workflow is skipped until `ORDERS_DEPLOY_ROLE_ARN` is set (see `spring-kafka-orders/deploy/DEPLOY.md`).
**s3-glue-pipeline**: ✅ complete (2026-12-25). Deploy workflow is in place but skipped
until `PIPELINE_DEPLOY_ROLE_ARN` is set (see `s3-glue-pipeline/deploy/DEPLOY.md`).
**langgraph-research-agent**: ✅ complete (2026-12-24).
**react-lambda-dashboard**: ✅ complete (2026-12-20). Deploy workflow skipped until
`DASHBOARD_DEPLOY_ROLE_ARN` is set (see `react-lambda-dashboard/deploy/DEPLOY.md`).
**springboot-angular-tasks**: ✅ complete (2026-12-18).
**rag-chatbot**: ✅ complete (2026-12-16).

## Next steps

1. **spring-ai-support-bot day 3:** `PgVectorStore` behind a profile (Testcontainers test,
   re-index only changed articles by content hash), `ChatClient.stream()` over SSE, and an
   Angular chat panel with clickable citations, the tool calls and Approve / Reject for
   pending deletes. Possibly an AWS deploy (ECS Fargate or App Runner + RDS pgvector, next to
   the board).
2. **Board follow-ups:** tasks by title ("delete the old report": the offline parser only knows
   ids), and pending actions in a shared store so a confirm can reach any instance.
3. **Eval:** add paraphrased questions written without looking at the articles, to measure
   how far word overlap really gets; the current questions were written alongside the
   articles. Known miss: "How do I change my password?" is answered instead of refused. The
   board cases likewise use phrasings the parser was written for.
4. **tasks-agent follow-ups (optional):**
   - Make cross-instance confirms safe: a conditional write in `DynamoDBSaver` when a resume
     claims a thread.
   - Run the eval with `TASKS_AGENT_LLM=openai` if a key is ever available.
   - Read the adapter layer version from its public SSM parameter instead of the template default.
5. Possible spring-kafka-orders follow-ups: a DLT alarm (Metrics Insights query, because the
   meter carries an `exception` dimension) and autoscaling on consumer lag.
6. None of the deploy workflows has run against AWS yet. Each needs its role ARN variable (see each
   project's DEPLOY.md).

## Run history

### 2027-01-02: spring-ai-support-bot day 2 (board tools)
- Issues: #131 (board client + in-memory board), #132 (`@Tool` methods + confirmation),
  #133 (offline tool-calling model + routing), #134 (API, eval, smoke test, CI),
  #135 (docs, progress, open-source ideas)
- PR #136 (20 commits):
  - **Board:** `TaskBoard` interface; `RestTaskBoard` on `RestClient` (404 →
    `TaskNotFoundException`, RFC 7807 detail + field errors → `TaskBoardException`, connection
    failures too) and `InMemoryTaskBoard` with the API's defaults, overdue rule and validation.
    `support-bot.board.mode` = `none` | `memory` | `rest` (+ `url`, timeouts).
  - **Tools:** `BoardTools` with `list_tasks`, `get_task`, `create_task`, `move_task`,
    `delete_task`. Refusals come back to the model as `{"error": ...}`. An `ActionLog` in the
    `ToolContext` records every call for the response. `delete_task` stores a `PendingAction`
    (15 min, taken once) instead of deleting.
  - **Routing:** `IntentRouter` (rules): how-to questions → articles, commands and "which tasks
    are …" → board. A test checks all 33 eval questions still go to the articles.
  - **Offline model:** `BoardCommandParser` (list by column/overdue, show/move/delete by id,
    create with title, priority and relative or ISO due dates, several commands per message)
    and `BoardCommandModel`, which emits `AssistantMessage.ToolCall`s, runs them through
    `ToolCallingManager` like Spring AI's own models, and replies from the tool results.
  - **Agent + API:** `BoardAgent` (ChatClient + tools + a system prompt with today's date) and
    `ChatService`. `/api/chat` now returns `mode`, `actions` and `pending`;
    `POST /api/actions/{id}/confirm` runs or drops the delete without the model (404 for
    unknown, used or expired ids); `/api/articles` reports `boardConnected`. With
    `support-bot.llm=openai` the board agent uses the OpenAI model (wiring tested, not run).
  - **Eval:** `BoardActionEvalTest`, 23 cases (route, exact tool calls, failures, pending and
    confirm/reject, end state, reply phrase): 23/23. The article eval is unchanged (hit@3
    1.00, MRR 0.96, correct 1.00, refusals 0.80).
  - **Smoke test / CI:** `BOARD=1 scripts/smoke-test.sh` creates, lists, moves and deletes
    (with confirm, then a 404 on reuse). CI runs it with no board, with the in-memory board,
    and against springboot-angular-tasks built from the repo; both eval reports go to the job
    summary. All three ran locally before the push.
  - **Tests:** 145 (from 48).
  - **Caught while building:**
    - A plain `RestClient.builder()` wrote `dueDate` as `[2027,1,10]`; `NewTask` now pins
      `yyyy-MM-dd`.
    - Spring AI's tool-result converter does the same to a `LocalDate`, so the offline reply
      said "due ". `TaskView.dueDate` is a string now (the OpenAI model would have seen the
      array too).
    - "Can you delete task 4?" wasn't parsed (the polite prefix was case-sensitive), and "; then"
      left "then" on the next clause.
- OPEN_SOURCE_IDEAS.md: added esploro-group/regulus #96 (tests for the tool-confirmation round
  trip). Re-checked llm-cassette #5 (and noted #3), fastagentic #36/#69 and citrus #2339, all
  still open and unassigned. Repaired a garbled review note. As before, only GitHub search
  reaches other repositories from here.

### 2027-01-01: spring-ai-support-bot day 1 (new project)
- Issues: #125 (scaffold + article ingestion), #126 (offline models), #127 (RAG service + API),
  #128 (eval + CI), #129 (docs, progress, open-source ideas)
- PR #130 (15 commits):
  - **Project:** Maven, Spring Boot 3.5.16, Spring AI 1.1.8 BOM (`spring-ai-client-chat`,
    `spring-ai-vector-store`, `spring-ai-starter-model-openai`). Every `spring.ai.model.*` is
    `none` in `application.yml`; the `openai` profile turns chat and embeddings on.
  - **Articles:** six Markdown files on the task board (statuses, priorities and due dates,
    overdue rules, the API, errors, Docker/AWS data), checked against springboot-angular-tasks'
    code (button labels, card contents, the 7-day RDS backup retention, the server's local date).
  - **Splitter:** one `Document` per `##` section ("Overview" for an intro), long sections
    split by paragraph, text starting "Title — Section", metadata `source/title/section/anchor`,
    name-based UUID ids.
  - **Offline models:** `HashingEmbeddingModel` (words + pairs in 1,024 signed dimensions,
    `1 + log tf`, IDF fitted on the articles at start-up, heading counted twice, unknown
    query words dropped, a reserved dimension for all-unknown queries) and `ExtractiveChatModel`
    (parses the numbered sections back out of the prompt and answers with the best one or
    two sentences, cited, or says it can't find it below 40% coverage).
  - **Service:** top-4 sections above 0.15 similarity; no sections means no model call. A
    follow-up with a pronoun or ≤2 content words is searched with the previous question. `[n]`
    markers that don't name a sent section are removed; no citation left = `grounded: false`.
  - **API:** `POST /api/chat` (question ≤500 chars, ≤10 history turns), `GET /api/articles`,
    RFC 7807 with an `errors` map.
  - **Eval:** 28 answerable + 5 unanswerable questions. hit@1 0.93, hit@3 1.00, MRR 0.96,
    correct 1.00, refusals 0.80 (thresholds 1.00 / 0.95 / 0.95 / 0.80). Report in the CI job
    summary.
  - **CI:** new `spring-ai-support-bot` workflow: `mvn verify`, and a smoke test
    (`scripts/smoke-test.sh`) against the packaged jar.
  - **Tests:** 48 (splitter, tokenizer, both models, prompt format, service with a scripted
    model, knowledge base, MockMvc, model wiring for offline and openai, eval).
  - **Caught while building:**
    - A query of only unknown words became a zero vector, and `SimpleVectorStore` throws on
      those ("Vectors cannot have zero norm"). Fixed with the reserved dimension.
    - `Set.of` in the stop-word list had "there" twice, which throws at class load.
    - The first eval run scored 0.75 correct, 0.89 hit@3. A generic unseen word ("cause",
      "possible") outweighed everything a sentence matched, and unknown words shrank every
      retrieval score below the threshold. Three article sentences were also reworded to use the
      words people ask with; the README says so, since it makes the scores optimistic.
    - A stale `target/eval-report.md` was read once after a run that had errored; check the
      build result before reading the report.
- OPEN_SOURCE_IDEAS.md: added stlahxm/llm-cassette #5 (record/replay for Spring AI's
  `ChatModel`). Retired spring-ai #7360 (PR #7506) and noted #7194 (PR #7199). Re-checked
  fastagentic #36/#69 (still free) and citrus #2339 (4 comments, unassigned).
- The OPEN_SOURCE_IDEAS check used GitHub search only; this run has no API access to other
  repositories.

### 2026-12-31: tasks-agent day 3, AWS (project complete)
- Issues: #119 (pause expiry + DynamoDB checkpointer), #120 (streaming confirm + origin check),
  #121 (Lambda package + CloudFormation), #122 (OIDC role, deploy workflow, smoke test),
  #123 (docs, progress, open-source ideas)
- PR #124 (24 commits):
  - **Expiry:** `TASKS_AGENT_PAUSE_TTL` (900 s). A pause older than that is deleted and can't be
    confirmed (404). `run()` and `stream()` sweep abandoned pauses from savers that don't
    expire their own items, at most once a minute.
  - **DynamoDB:** `DynamoDBSaver` stores one item per checkpoint (`c#ns#id`) and per write
    (`w#ns#id#task#idx`), with an `expires_at` TTL. Reads skip expired items, and the newest
    checkpoint is found with a reverse query. Special writes replace earlier ones and ordinary
    writes are conditional puts. Tested on moto: a pause on one agent instance is confirmed on
    another, plus TTL, list order and `before`/`limit`/`filter`, `delete_thread` and versions.
  - **Confirm:** `resume_stream()` and `POST /chat/{thread_id}/confirm/stream`, which gives 404
    before any event. Each resume claims its thread (`_claim`/`_release`) instead of holding one
    global lock, and a failed resume releases its claim. The web panel streams the reply after
    Approve / Reject into the same message and shows a 404 for an expired pause.
  - **Origin check:** with `TASKS_AGENT_ORIGIN_SECRET` set, every route needs `X-Origin-Verify`
    (`hmac.compare_digest`, 403 otherwise). `/healthz` stays open for the adapter's readiness
    check.
  - **Secrets:** `OPENAI_API_KEY_SECRET_ARN` → Secrets Manager → `OPENAI_API_KEY` at start-up.
  - **Package:** `deploy/build.sh` builds a zip with pip `--platform manylinux2014_aarch64
    --only-binary`. boto3 is left out because the runtime has it, and langchain-openai is
    included. It comes to 25 MB zipped and 95 MB unzipped. `run.sh` execs uvicorn on
    `$LAMBDA_TASK_ROOT`.
  - **`deploy/template.yaml`:**
    - Lambda python3.12 on arm64 with the LambdaAdapterLayerArm64 v30 layer
      (`AWS_LWA_INVOKE_MODE=response_stream`)
    - a function URL in `RESPONSE_STREAM` mode, with both the `InvokeFunctionUrl` and
      `InvokeFunction` (`InvokedViaFunctionUrl`) permissions
    - DynamoDB with TTL, and a private S3 bucket with a TLS-only policy
    - CloudFront: `/chat*` and `/healthz` go to the function with the secret header,
      CachingDisabled, no compression and AllViewerExceptHostHeader; everything else comes from
      S3 through OAC
    - reserved concurrency, and a Rule that requires a secret when the model is openai
  - **`deploy/github-oidc-role.yaml`:** a zip bucket with 30-day expiry, a deploy role
    (environment `tasks-agent-production`) and an execution role scoped to the generated names.
  - **Smoke test:** `scripts/smoke_test.py` checks health, chat and the stream, then creates a
    task, rejects its delete, checks the task is still there, approves the delete and expects
    404 on a second confirm. `--expect-forbidden` checks the direct URL and `--panel` the site.
  - **CI:**
    - `tasks-agent` runs the smoke test against uvicorn, with and without the secret, and
      against the x86_64 zip started with `run.sh`.
    - The new `tasks-agent-deploy` workflow runs cfn-lint and 16 template checks. On main it
      builds, deploys, uploads the panel, invalidates and runs the smoke tests. It is skipped
      until `TASKS_AGENT_DEPLOY_ROLE_ARN` is set.
  - **Tests:** 159 pytest (from 130), 16 deploy checks and 33 Vitest (from 30). The eval is still
    26/26.
  - **Caught while building:**
    - The first smoke run read `get_task`'s result as `{"task": ...}`. It is the task itself.
    - A test assumed the offline model handles "close 1 and delete 2" in one turn. It doesn't;
      only the scripted model in `test_confirm.py` does.
    - `run.sh` first hard-coded `/var/task`, so the package couldn't be started outside Lambda.
      It now uses `LAMBDA_TASK_ROOT`, which is how CI runs it.
    - cfn-lint read a `{...}` in a description as YAML.
- OPEN_SOURCE_IDEAS.md: re-checked fastagentic #36 and #69 (still free; PR #158 for #37 now has
  4 comments) and citrus #2339 (PR #2493 open, #2489 closed). Retired aws-lambda-web-adapter
  #968, which already has PR #969. Repaired a duplicated sentence in the review note.

### 2026-12-30: tasks-agent day 2 (confirm, streaming, web panel)
- Issues: #112 (confirm before delete), #113 (eval confirmations), #114 (SSE streaming),
  #115 (React panel), #116 (docs, progress, open-source ideas)
- PR #117 (21 commits):
  - **Confirm:** a `confirm` node routes any turn with a `DESTRUCTIVE_TOOLS` call to
    `interrupt({"pending": ...})`. `TasksAgent.resume(thread_id, approved)` resumes with
    `Command(resume=...)`. Rejected deletes get a `rejected` result, and the turn's other calls
    still run. Each request has its own thread, and finished threads are deleted from the
    checkpointer. `InMemorySaver` is the default; `TASKS_AGENT_CHECKPOINT_DB` switches to
    `SqliteSaver`, and a paused delete survives an API restart. `TASKS_AGENT_CONFIRM=0` turns
    it off. The CLI asks `[y/N]`.
  - **API:** `/chat` returns `thread_id` + `pending`. `POST /chat/{thread_id}/confirm` (404
    when nothing is waiting; thread ids are validated).
  - **Streaming:** `POST /chat/stream` from `graph.stream(stream_mode=["messages", "updates"])`
    sends `tool_call`, `tool_result`, `token`, `confirm_required`, `done`, and `error` if the
    run fails mid-stream. `text_of()` joins content-block lists (the fastagentic #36 bug) in
    both the stream and `run()`. The offline model streams words and `tool_call_chunks`.
  - **Eval:** delete cases carry `confirm: true|false`. An unexpected pause, or a missing one,
    is a problem. New cases: a rejected delete and a delete by title. 26/26, 1.00/1.00.
  - **Web:** `tasks-agent/web` (React 19, Vite, Vitest), with an SSE reader over `fetch`, a
    typed client, a pure reducer, a message list, a tool trace, a confirm prompt and a
    composer. A `tasks-agent-web` CI workflow. Checked in a browser against the fake board
    (screenshot in `web/docs/`).
  - **Tests:** 130 pytest (from 85) and 30 Vitest.
  - **CI:** the `tasks-agent` and `tasks-agent-web` runs for the PR sat in the queue for over an
    hour with no hosted runner assigned. The PR was merged after the same steps passed on a fresh
    clone of the PR head (pytest, the eval at 26/26, and npm ci, lint, typecheck, test and
    build). Check that the `main` runs went green.
  - **Caught while building:**
    - Model turns counted the history's assistant messages.
    - Two concurrent confirms both ran the delete; `resume` is now serialized and a test
      fires four at once.
    - With confirmation in the graph, the recursion limit no longer meant "max model turns",
      so the model node now enforces `max_steps` itself.
    - The panel showed a paused delete as "running…".
- OPEN_SOURCE_IDEAS.md: re-checked fastagentic #36 and #69 (still free; open PR #158 fixes #37
  in the same adapter) and citrus #2339 (PR #2493 still open).

### 2026-12-29: tasks-agent day 1 (new project)
- Issues: #104 (client + fake backend), #105 (tools), #106 (agent loop + offline model),
  #107 (eval + CI), #108 (API, CLI, READMEs), #110 (progress + open-source ideas)
- PR #109 (21 commits):
  - **Client:** typed `httpx` client for `/api/tasks`; RFC 7807 problems become `TaskNotFound`,
    `ValidationFailed` (field map), `Conflict`, `ApiUnavailable`.
  - **Fake backend:** the API in memory on `httpx.MockTransport`, copying `TaskService`'s order
    (due date nulls last, then priority, then id), `overdue`, filters, limits and problem+json.
  - **Tools:** `list_tasks`, `get_task`, `create_task`, `update_task`, `move_task`,
    `delete_task` as `StructuredTool`s with pydantic schemas. `update_task` reads and PUTs the
    merged body, because the API's PUT replaces every field. Errors are returned as results.
  - **Agent:** LangGraph `StateGraph` (model → `ToolNode` → model), recursion limit set so
    `max_steps` = model turns, today's date in the system prompt, a tool-call trace.
    `TASKS_AGENT_LLM=openai` uses `ChatOpenAI` (not run: no key here).
  - **Offline model:** a rule-based `BaseChatModel` that emits `tool_calls`. Lists the board and
    matches a title when there is no id, asks when ambiguous, resolves relative dates.
  - **Eval:** `evals/board.json` (6 tasks, today fixed) + `evals/requests.jsonl` (24 cases).
    Checks the call sequence (argument subset), end state (`state`/`created`/`deleted`/
    `unchanged`) and reply text, and reports call precision/recall. Offline: 24/24, 1.00/1.00,
    and CI fails below that.
  - **API/CLI:** `POST /chat` (bounded message/history, user/assistant turns only), `/healthz`;
    `python -m tasks_agent [--fake] [--trace]` with a prompt loop.
  - **Tests:** 85 pytest, passing locally on 3.11 and 3.13; CI green on 3.11–3.13.
  - **Caught while building:**
    - The eval caught "remind me to renew the TLS certificate in 10 days" creating a task
      titled "… in 10 days".
    - The first smoke run had "remove the due date from task 2" **deleting** task 2 and
      "what am I working on?" asking which task to start. Clearing a due date is now checked
      before delete, and questions are never read as status moves. Both are eval cases now.
    - The scorer treated `move_task`'s `status` like a `list_tasks` filter.
    - The recursion limit first allowed one model turn more than `max_steps`.
- OPEN_SOURCE_IDEAS.md: added neul-labs/fastagentic #36 (LangChain content-block chunks
  streamed as a list repr; #69 LangGraph interrupts as a backup). Retired neul-labs/ormai #166
  (open PR #175). Re-checked citrus #2339 (PR #2493 open for the file endpoint page).

### 2026-12-28: spring-kafka-orders day 3, AWS (project complete)
- Issues: #96 (aws profile, MSK IAM), #97 (CloudWatch export + lag alarm), #98 (CloudFormation),
  #99 (OIDC roles + deploy workflow), #100 (DEPLOY.md, READMEs, complete)
- PR #101 (14 commits):
  - **`aws` profile:** `aws-msk-iam-auth` 2.4.1, with SASL_SSL + `AWS_MSK_IAM` for the producer,
    both consumers and the admin client. The AWS SDK BOM 2.60.4 gives one SDK version.
  - **CloudWatch:** an optional Micrometer registry (`orders.cloudwatch.*`, on in the profile)
    that pushes only `orders.*` meters.
  - **`deploy/template.yaml`:** MSK Serverless (IAM only), RDS PostgreSQL 16 with a managed
    password, and an admin token generated in Secrets Manager as `<stack>/admin-token`. Fargate
    runs behind an ALB, with HTTPS + redirect when given a certificate and a 404 for
    `/actuator/prometheus`. The task role covers only `orders.events`, its DLT and the two
    consumer groups, and puts metrics only in `spring-kafka-orders/<stack>`. A custom-resource
    Lambda reads the IAM bootstrap brokers. Alarms for outbox lag (metric math ms → s, 5 min)
    and no healthy task go to SNS.
  - **`deploy/github-oidc-role.yaml`:** ECR repository with immutable tags, an OIDC deploy role
    limited to the `orders-production` environment, and an execution role scoped to the
    stack's generated names.
  - **`spring-kafka-orders-deploy` workflow:** cfn-lint + pytest on PRs. On main it builds the
    image, pushes it to ECR, deploys, waits until stable and runs the smoke test through the
    ALB with the token masked. It is skipped until a role is set.
  - **Smoke test:** new `SMOKE_METRICS=hidden` mode.
  - **Tests:** 81 Java (was 74; `AwsProfileTest`, `CloudWatchMetricsConfigTest`) and 36 pytest
    template checks. CI green: verify, compose, check.
  - **Caught while building:**
    - Micrometer's CloudWatch registry publishes the lag gauge as
      `orders.outbox.oldest.unsent.age.value` in **milliseconds**, not
      `orders.outbox.oldest.unsent.age` in seconds. An alarm written from the Prometheus name
      would never have fired. A Python test now reads the metric name from the Java test, so
      the two can't drift.
    - `aws-msk-iam-auth` pulled SDK 2.60.4 while the CloudWatch client wanted 2.31.78. The BOM
      fixes that.
    - Exposing the app through the ALB would also have published `/actuator/prometheus`.
- OPEN_SOURCE_IDEAS.md: added micrometer #6579 (AWS SDK v2 metrics binder) and citrus #2339
  (YAML DSL docs checklist, JMS/JDBC pages open). Retired langchain-aws #1620, aws-sdk-pandas
  #3632, spring-kafka #5061 and langgraph #10250, which now have PRs. GitHub search
  (`search/issues`) works from here for checking state and linked PRs.

### 2026-12-27 — spring-kafka-orders day 2: housekeeping, metrics, DLT replay, projection
- Issues: #89 (housekeeping), #90 (Prometheus metrics), #91 (DLT inspection + replay), #92 (order projection), #93 (smoke test, docs)
- PR #94: `Housekeeper` deletes sent outbox rows after 7 days and `processed_events` after 30, in
  1 000-row select-then-delete transactions; unsent rows are never deleted (V2: index on
  `processed_at`). Micrometer + `/actuator/prometheus`: outbox unsent count and oldest-unsent age
  (sampled every 10 s, not per scrape), relay sent/failures by type, payment outcomes, projection
  results, DLT published (tagged with the listener's exception, not Spring's wrapper) and
  replayed, housekeeping deletes. `GET /admin/dlt` + `POST /admin/dlt/replay` behind a bearer
  token (≥ 16 chars, constant-time compare; no token → 404). Each DLT record is replayed at most
  once (V3 `dlt_replays`, row committed after the ack, 409 on a second replay). The replay keeps
  the key, value and eventId and adds a `replayedFromDlt` header. `orders-projection` consumer
  group → `order_summaries` (V4): it locks the row and applies a snapshot only when its
  `orderVersion` is newer. `GET /customers/{id}/orders` serves the summaries with counts per
  status. Event parsing moved into a shared `OrderEventParser`. The smoke test checks the
  projection, the meters and the token check; it passed locally on the Docker-free runner and in
  CI. 74 tests (was 46).
  Caught while building: the cached context of the first Kafka test class kept its outbox relay
  polling the shared in-memory H2 database and sent the next class's rows to its own broker
  (3 flow tests timed out). Both Kafka test classes are now `@DirtiesContext`. A poison record is
  dead-lettered once per consumer group, so the DLT listing now shows the original group.
- OPEN_SOURCE_IDEAS.md: added micrometer #7516 (KafkaMetrics drops meters when a MeterFilter adds
  a tag), found through goodfirstissue.org's index; GitHub issue pages can't be fetched from here

### 2026-12-26 — spring-kafka-orders started: API, outbox, Kafka relay, idempotent consumer, DLT
- Issues: #82 (scaffold, domain, schema), #83 (REST API + idempotency), #84 (outbox + relay), #85 (idempotent consumer + DLT), #86 (CI, Compose, README)
- PR #87: `Order` aggregate (2-dp totals, PLACED → CONFIRMED / CANCELLED, confirmed can still be
  cancelled), Flyway V1 (orders, order_lines, outbox, processed_events) on H2 and PostgreSQL.
  API: `POST /orders` with `Idempotency-Key` (canonical SHA-256 fingerprint; 201 / 200 +
  `Idempotent-Replayed` / 422 on reuse; the loser of a concurrent unique-key race re-reads the
  winner — 4 parallel requests → 1 order, tested), get, list by status (newest first, size ≤ 100),
  cancel (409 on illegal transitions), RFC 7807 with per-field errors. Outbox written in the same
  transaction (`Propagation.MANDATORY`); relay sends in id order with key = order id and
  `eventId`/`eventType` headers, marks sent after the ack, stops at the first failure, records
  attempts + truncated error, locks `FOR UPDATE` without SKIP LOCKED (second relay waits, then
  gets nothing — tested on PostgreSQL 16 and H2). Payment consumer: `processed_events` row +
  order change + next outbox event in one transaction, decline above a limit, skip cancelled
  orders; `DefaultErrorHandler` fixed back-off → `orders.events.DLT` on the same partition,
  invalid records/missing orders not retried. Embedded-Kafka end-to-end test (confirm, decline,
  redelivery handled once — waits on the group's committed offsets — poison record → DLT and
  consumer keeps going). Docker-free runner (`mvn spring-boot:test-run` with an embedded KRaft
  broker), `scripts/smoke-test.sh` (passed locally and in CI), Dockerfile, Compose (PostgreSQL 16
  + apache/kafka 3.9.1 KRaft), `spring-kafka-orders` workflow. 46 tests.
  Caught while building: primitive `@Version` + assigned UUID made `save()` select + merge and
  bump the version to 1 (now `Long`); the constrained header param made Spring validate the
  whole method, collapsing body errors into one `request` error (now per field); CI's
  Testcontainers pull failed after 7 min on ECR Public "Data limit exceeded" (now pre-pulled
  with a Docker Hub fallback, `scripts/pull-image.sh`).
- OPEN_SOURCE_IDEAS.md: added spring-kafka #5061 (share container + ErrorHandlingDeserializer)
  and InditexTech/scs-outbox #165 (toolchain update in a Spring outbox library); both ask-first

### 2026-12-25 — s3-glue-pipeline finished: moves, quality summary, Athena check, Spark job, deploy
- Issues: #74 (orders that move day), #75 (quality summary), #76 (Athena check), #77 (Glue Spark job), #78 (OIDC deploy, docs, complete)
- PR #79: sharded `order_id → dt` index (`_index/orders/shard=XX.json`, 256 shards, only
  needed shards read/written); a newer version on another day removes the stored copy from
  the old partition (emptied partitions deleted), an older one is ignored; partitions before
  index, so a run stopped in between is fixed by a rerun (tested); `pipeline.order_index`
  rebuild with `--remove-duplicates`; manifest `quality` (rows per status/currency, exact
  per-currency totals, rejects by column, failed runs too); `pipeline.athena_check`
  (validated SQL, polling with stop on timeout, paging, exit 0/1/2) and an Athena checks
  workgroup (encrypted, 7-day results, 1 GiB cutoff); demo now moves A-1015 to the 25th.
  73 tests (was 49).
- PR #80: `pipeline/spark_job.py` + `glue/orders_spark_job.py` (Glue 5.0 / Spark 3.5):
  `parse_csv` on executors, window de-dupe, upsert tie rules as a join, moves via a join on
  the whole curated table, dynamic partition overwrite with `TIMESTAMP_MICROS`; tests run
  both jobs on the same input and assert identical rows and manifest counts (passed first
  time except a `file:/` vs `file:///` path mismatch in the quarantine key, fixed);
  optional stack resources with a separate scoped role; `spark` CI job (Java 17, Python
  3.11). OIDC deploy role + CloudFormation execution role (`deploy/github-oidc-role.yaml`),
  `s3-glue-pipeline-deploy` workflow (skipped until configured), DEPLOY.md. 87 tests.
  Project complete.
- OPEN_SOURCE_IDEAS.md: added aws-samples/dbt-glue #673; aws-sdk-pandas #3632 re-checked
  via goodfirstissue.org (still open/unassigned); direct GitHub issue pages couldn't be
  fetched today

### 2026-12-24 — research agent finished (live evals); s3-glue-pipeline started
- Issues: #65 (search failures in results), #66 (live evaluation), #67 (docs, complete), #68 (pipeline transforms), #69 (S3 storage + job), #70 (Glue job, CloudFormation, CI)
- PR #71 (research agent): `Finding.error` / `ResearchResult.search_failures` (CLI warning,
  web UI warning, optional field for older servers); `evaluate --live` with
  `evals/live_questions.json` (6 questions, canonical Wikipedia URLs), Wikipedia + page fetching,
  incomplete cases (failed searches) left out of the means, exit 3 inconclusive, `--case`,
  `--pause`, live thresholds 0.5/0.7. The first live run found Wikipedia full-text search
  matching question words and never returning *Server-sent events* → queries now use content
  words; the second run found and cited it. Recorded run: 2 of 6 scored (1.00/1.00), 4 incomplete
  (HTTP 429 / `search-too-busy`). Python 212 tests (was 199), web 40 (was 38). Project complete.
- PR #72 (s3-glue-pipeline): `transform.py` (every-reason validation, tz-aware timestamps → UTC,
  2-dp `decimal(12,2)` amounts, whole-file rejects, latest-version de-dupe, lineage-preserving
  upsert), `storage.py` (paginated listing, gzip + size limit, explicit Arrow schema, partition
  rewrite new-file-first, failed deletes raise, JSONL quarantine), `job.py` (reject guard before
  curated writes, per-partition upsert, unchanged partitions skipped, manifest, `{yesterday}`
  prefixes, CLI), Glue entry + wheel, CloudFormation (cfn-lint clean; role deletes only under
  `curated/orders/`, `MaxConcurrentRuns: 1`, partition projection, EventBridge → SNS), demo on
  moto, CI on 3.9/3.12/3.13. 49 tests. Caught while building: re-sending an unchanged row
  overwrote its lineage and rewrote the partition (now kept / skipped); CI found setup-python
  has no 3.9 for the current Ubuntu image (moved to uv) and that Parquet scripts on uv's 3.9 build
  abort at interpreter exit ~60% of the time with pyarrow 19–21 (reproduced with a two-line
  script; tests unaffected, demo skipped on 3.9)
- OPEN_SOURCE_IDEAS.md: added aws-sdk-pandas #3632 (ask first, not labelled); dataloom #880 now
  claimed; other GitHub pages couldn't be re-checked (fetch limit)
- One unexplained research-agent test failure in a local run, not reproduced in 28 reruns

### 2026-12-23 — langgraph-research-agent: run history, retention and the React web UI
- Issues: #58 (`GET /research` history), #59 (delete + retention), #60 (UI: ask, progress, cited report), #61 (UI: plan review, history, resume), #62 (UI CI, `RESEARCH_WEB_DIR`, docs)
- PR #63 (history): `history.py` indexes threads with one grouped SQL query on SQLite (storage
  dict in memory, `checkpointer.list` fallback) and decodes created/updated times from the uuid6
  checkpoint ids, so no blobs are read. `GET /research?limit&cursor` (cursor = last row's newest
  checkpoint id, made-up cursors 422), `DELETE /research/{id}` (204/404/409),
  `RESEARCH_RUN_RETENTION_DAYS` pruning at startup (never a run in progress), CLI `--list-runs`,
  `--delete-run`, `--prune-runs`. 194 tests (was 166); smoke-tested against a real SQLite file.
- PR #64 (web UI): `web/` React 19 + TS + Vite. SSE read from `fetch` bodies (streaming endpoints
  are POSTs), typed client with FastAPI `detail` normalisation, run reducer, live timeline, plan
  review form, report with `[n]` → source links, run history with load more / resume / delete,
  `?run=` URL state. Backend: `/research/{id}/resume/stream`, `RESEARCH_WEB_DIR` serves the build.
  `research-agent-web` CI. Web 38 tests, Python 199. Integration test caught a rejected plan
  edit (422) discarding the user's edits (form unmounted while the request was in flight) —
  fixed. Chromium check against uvicorn serving the build: edited plan → 3 researchers → approved
  report, citation jump, reopen by URL, no console errors.
- OPEN_SOURCE_IDEAS.md: added c2siorg/dataloom #880 (FastAPI 422 arrays in a React toast);
  GitHub issue pages couldn't be re-checked today (fetch limit)

### 2026-12-22 — langgraph-research-agent: checkpointed runs, plan review, resume, evaluation
- Issues: #50 (SQLite checkpointer), #51 (plan review with `interrupt()`), #52 (run endpoints + CLI), #53 (search concurrency), #54 (evaluation set), #55 (docs)
- PR #56 (runs): `RESEARCH_CHECKPOINT_DB` → `SqliteSaver` (WAL) or in-memory; run id = `thread_id`;
  state models registered via `allowed_msgpack_modules` (LangGraph 1.3 warned they'd be blocked
  on read-back). `review_plan` node interrupts after the planner (separate node so resuming
  doesn't repeat the LLM plan call); edits cleaned/capped, invalid answers 422 and the run stays
  paused. Service run states awaiting_plan / running / interrupted / done, per-process guard
  against driving a run twice. API: run-shaped `POST /research`, `GET /research/{id}`,
  `/plan`, `/plan/stream`, `/resume`; SSE `run` and `plan` events. CLI `--review-plan`,
  `--resume`, `--checkpoint-db`. Verified by killing and restarting uvicorn mid-review.
  146 tests (was 111).
- PR #57 (evals + hardening): `RESEARCH_SEARCH_CONCURRENCY` semaphore (held through retries);
  `evals/questions.json` + `python -m research_agent.evaluate` (macro precision/recall, misses
  listed, exit 1 below threshold). Baseline 0.96 / 0.94 exposed two offline-model bugs — awkward
  "How does X support Y work?" plans and a weak runner-up sentence citing the wrong page — fixed
  to 1.00 / 1.00, CI gate at 0.95. A live Wikipedia run found the critic rewriting an unchanged
  "could not find sources" draft until the budget ran out (now stops when a rewrite is identical,
  unless new searches were requested) and HTTP-200 `search-too-busy` replies not being retried
  (now retried). 166 tests.
- OPEN_SOURCE_IDEAS.md: langchain-aws #1620 re-checked; langgraph #7644 noted as claimed;
  langgraph #10250 and fds #379 couldn't be re-checked (fetch limit)

### 2026-12-21 — langgraph-research-agent: graph, search, SSE API and CLI
- Issues: #43 (scaffold, state, LLM), #44 (search + fetch), #45 (graph), #46 (API + CLI), #47 (CI + docs)
- PR #48 (core): env settings; typed state with a source reducer that de-dupes by normalised URL
  and orders by (sub-question, rank) for stable `[n]` numbers across parallel researchers;
  `LLM` interface with a deterministic offline model and a LangChain chat-model adapter
  (fence-tolerant JSON); offline corpus / Wikipedia / Tavily search; page fetcher that only reads
  public addresses (re-checked per redirect hop), HTML → text, sentence chunking; planner →
  researchers via `Send` → writer → critic (mechanical citation checks before any LLM review,
  follow-up searches, revision guard, stop when there are no sources) → finalize; CI on 3.11–3.13.
  81 tests. A hand run of the offline graph caught repeated sentences, over-citation and awkward
  "limitations of …"/"compare to" sub-questions — fixed.
- PR #49 (API + CLI): service layer, FastAPI `/health`, `/research`, `/research/stream` (SSE `node`
  events → `done`/`error`, hidden internal errors), CLI with `--stream`/`--json`/exit codes,
  README with Mermaid diagram. Live Wikipedia runs found two real bugs: parallel researchers got
  HTTP 429 → retries with capped backoff honouring `Retry-After`; fetched Wikipedia text carried
  `[1][2]` footnotes that the critic flagged as citations to non-existent sources → footnotes
  stripped. Prompts now mark source text as untrusted data. 111 tests. Verified SSE with curl
  against uvicorn.
- OPEN_SOURCE_IDEAS.md refreshed: langchain-aws #1620, langgraph #10250 added; fds #379 re-checked;
  notify-proxy #88 and open-wearables #2176 moved to backups (couldn't re-check today)

### 2026-12-20 — react-lambda-dashboard: dimension filters, producer client, auto-refresh, OIDC deploy
- Issues: #37 (dimension filters + `/dimensions`), #38 (`metrics_client` producer), #39 (picker, auto-refresh, ticks), #40 (OIDC deploy)
- PR #41 (backend + producer): `dimension=key:value[,…]` on summary/series as a DynamoDB
  `FilterExpression` (values may contain `:`; malformed/conflicting/too many → 400),
  `GET /metrics/{name}/dimensions` (projected read, 100 values per key, `truncated` keys),
  new SAM route, dev server joins repeated query params like HTTP API, sample events.
  New `producer/metrics_client`: botocore SigV4 (`execute-api`, re-signed per attempt),
  batches ≤ 500, capped full-jitter retries on 429/5xx/connection errors honouring
  `Retry-After`, no retry on 4xx, unsent events kept buffered; CLI; producer IAM policy;
  CI. Backend 109 tests (was 84), producer 37. Verified signed and unsigned sends against the dev server.
- PR #42 (frontend + deploy): 1-2-5 axis ticks, client `dimensions()` + filter, `?dim=` URL
  state cleared on metric change, region picker (hidden if `/dimensions` fails), `?live=1`
  auto-refresh that never overlaps loads and pauses in hidden tabs. 68 tests (was 47).
  Chromium check: 7-day orders 1,257 = eu-west-1 630 + us-east-1 627. `deploy/frontend-hosting.yaml`
  (private S3 + CloudFront OAC, CSP without inline code — built `dist/` checked under it, no
  violations), `deploy/github-oidc-role.yaml` (trusts one GitHub environment only, scoped to
  `metrics-dashboard-*`, PassRole only to Lambda), `dashboard-deploy.yml` (template checks on
  PRs; deploy + smoke test unsigned 403 / signed ingest / deep link on main when configured),
  DEPLOY.md. 19 template/workflow checks; cfn-lint and actionlint clean. cfn-lint caught an
  invalid `apigateway:TagResource` action in the role policy.
- OPEN_SOURCE_IDEAS.md refreshed: notify-proxy #88 added; fds #379 and open-wearables #2176 re-checked; template #2547 moved to "previously listed"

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
