# Spring AI support bot

A support assistant for the [task board](../springboot-angular-tasks/), built with
Spring Boot 3.5 and Spring AI 1.1. It answers questions from a set of help articles with
retrieval-augmented generation and cites the sections it used, so every claim links back to
an article. It can also act on the board through Spring AI tools ("show overdue tasks",
"move task 3 to done"), and a delete only happens after the user confirms it. It's the Java side of this repo's LLM work: [rag-chatbot](../rag-chatbot/) and
[tasks-agent](../tasks-agent/) are the Python side.

**Status:** 🚧 In progress.
- Day 1 (2027-01-01): the articles, retrieval, answers with checked citations, the REST API,
  offline models and an eval in CI.
- Day 2 (2027-01-02): board tools over the springboot-angular-tasks API, routing between
  answers and actions, deletes behind a confirmation, an offline tool-calling model and a
  23-case action eval.
- Next: a pgvector store, streaming and an Angular chat panel.

## How it works

```
help articles (Markdown)
   │  MarkdownSectionSplitter: one Document per "##" section, long ones split by paragraph
   ▼
VectorStore (SimpleVectorStore, in memory) ◀── EmbeddingModel
   │  top-k sections above a similarity threshold
   ▼
SupportService ── prompt: system rules + history + numbered sections + question ──▶ ChatClient ─▶ ChatModel
   │  keeps only [n] citations that point at a section it sent; none left = not grounded
   ▼
POST /api/chat → { mode: ANSWER, answer, grounded, citations, retrieved }
```

### Acting on the board

```
message ─▶ IntentRouter ── question ("How do I…", "Can I…", "What does…") ──▶ SupportService (above)
              │
              └── command ("show overdue tasks", "move task 3 to done", "Which tasks are late?")
                     ▼
                  BoardAgent ── ChatClient + BoardTools (@Tool) + ActionLog in the ToolContext ──▶ ChatModel
                     │           list_tasks · get_task · create_task · move_task · delete_task
                     │                              │
                     │                              ▼
                     │                   TaskBoard: RestTaskBoard (RestClient → /api/tasks) or InMemoryTaskBoard
                     ▼
POST /api/chat → { mode: ACTION, answer, actions: [{tool, arguments, ok, result}], pending }
POST /api/actions/{pending.id}/confirm {"approved": true|false} → the delete runs (or not), once
```

- **Routing:** `IntentRouter` is rules, not a model, so a message always goes the same way and
  routing costs nothing. How-to questions go to the articles; a command verb first ("delete",
  "move", "mark", "add"…, also after "please" or "can you") about tasks or a task id, or
  "which/what tasks are …" about the board's contents, goes to the board. A test checks that
  none of the 33 eval questions is taken for a command.
- **Tools:** `BoardTools` has five `@Tool` methods. Results are small JSON objects (id, title,
  status, priority, due date, overdue). Anything the board refuses (an unknown id, a bad status
  or date, the board being down) comes back to the model as `{"error": "..."}`, so the user
  hears what went wrong instead of getting a 500. Statuses are read loosely ("in progress",
  "done", "to-do").
- **Confirmation:** `delete_task` deletes nothing. It checks the task exists, stores a
  `PendingAction` (15 minutes, `support-bot.board.confirm-ttl`) and tells the model the delete
  is waiting. The API returns it as `pending`, and `POST /api/actions/{id}/confirm` runs or drops
  it without the model, so a confirmation can only delete the task that was shown. An id can be
  used once (`take` removes it atomically); unknown, used and expired ids are 404.
- **What happened:** each request gets an `ActionLog` in Spring AI's `ToolContext` (the model
  never sees it). Every tool call is recorded with its arguments and outcome and returned as
  `actions`, so a client can show what the bot did, not only what it says it did.
- **The board:** `support-bot.board.mode` is `none` (the default: commands get a short "not
  connected" reply), `memory` (a board in the bot's memory, with the same default, overdue and
  validation rules as the real API) or `rest` (`RestTaskBoard` on Spring's `RestClient`, with
  connect/read timeouts; 404 → `TaskNotFoundException`, RFC 7807 errors → the board's own
  message and field errors).

- **Articles:** six Markdown files in `src/main/resources/knowledge/` that describe the task
  board as it is built (statuses, priorities and due dates, overdue rules, the REST API,
  errors, Docker and AWS). Each `##` section becomes one Spring AI `Document` whose text starts
  with "Article title — Section", with `source`, `title`, `section` and `anchor` metadata and a
  name-based UUID, so re-indexing replaces sections instead of adding copies.
- **Retrieval:** `VectorStore.similaritySearch` with `topK` (4) and a similarity threshold.
  When nothing passes the threshold, the model isn't called at all.
- **Follow-ups:** a question with a pronoun ("can I undo it?") or only one or two content words
  is searched together with the user's previous question, so it finds the same topic. The model
  still gets the question as asked, with the history as chat messages.
- **Citations:** the model is told to cite `[n]` after each sentence. `SupportService` removes
  any `[n]` that doesn't name a section it sent, lists the ones left in order of first use, and
  marks an answer with no citation as `grounded: false`.

### Offline models

The app, its tests and CI run without an API key. `support-bot.llm=offline` (the default) wires
three small models written for this project:

| Model | What it does |
|---|---|
| `HashingEmbeddingModel` (Spring AI `EmbeddingModel`) | Stemmed words and word pairs hashed into 1,024 signed dimensions, weighted by `1 + log(tf)` and by IDF learned from the articles at start-up (`fit`). The section heading counts twice. Words the articles don't contain are dropped from queries, and a query of only unknown words gets a reserved dimension, so it scores 0 against everything instead of crashing the store on a zero vector. |
| `ExtractiveChatModel` (Spring AI `ChatModel`) | Reads the numbered sections back out of the prompt, scores each sentence by the IDF weight of the question terms it covers (heading terms at half weight), and answers with the best one or two sentences, each cited. Below 40% coverage it says it couldn't find the answer. It never writes words that aren't in a section. |
| `BoardCommandModel` (Spring AI `ChatModel`) | Reads commands out of the last message (`BoardCommandParser`: list by column or overdue, show/move/delete by id, create with a title in quotes or after "called", "high priority", "due tomorrow / in 2 weeks / 2027-01-10"; several joined by "and", "then" or ";") and answers with `AssistantMessage.ToolCall`s. Like Spring AI's own models it runs them through `ToolCallingManager` (unless internal tool execution is off), is called again with the results and writes the reply from them. It never says a task changed unless a tool result says so. |

With `SPRING_PROFILES_ACTIVE=openai` and `OPENAI_API_KEY` set, Spring AI's OpenAI
auto-configuration supplies `gpt-4o-mini` and `text-embedding-3-small` instead; the rest of the
app is unchanged, and the board agent gets the same OpenAI model, which runs the tools itself
with a short system prompt (today's date, the columns, "never claim an action a tool didn't
report", "a delete waits for confirmation"). That setting is wired and tested (`AiConfigTest`,
`BoardAgentConfigTest`), but hasn't been run against the API, since there is no key here.

## Eval

`SupportBotEvalTest` runs 33 questions through the whole service: 28 that an article answers
(with the section that should answer it and a phrase the answer must contain) and 5 it can't.
It writes `target/eval-report.md` (CI adds it to the job summary) and fails the build below the
thresholds.

| Metric | Offline result | Threshold |
|---|---|---|
| hit@1 (expected section retrieved first) | 0.93 | — |
| hit@3 | 1.00 | 1.00 |
| MRR | 0.96 | 0.95 |
| Correct answers (grounded, cites the expected section, contains the phrase) | 1.00 | 0.95 |
| Refusals on the 5 unanswerable questions | 0.80 | 0.80 |

What the numbers don't show:

- **The miss:** "How do I change my password?" is answered with "Priority only changes the
  order of cards [1]." The offline model matches words, and "change" is in that sentence. An
  LLM would refuse here. The case stays in the eval as a known failure.
- **Tuning on the eval:** the first run scored 0.75 correct. Most of the gain came from the
  models (IDF in both, dropping unknown words from queries, heading weight, unknown-word
  weighting in the answer model), and three sentences in the articles were reworded to use the
  words people ask with ("counts as overdue", "120 characters long", "maximum length", "before a
  due date or deadline"). Because the questions were written alongside the articles, these
  scores are optimistic for questions phrased differently. Synonyms ("remove" vs "delete") don't
  meet at all.

### Board actions eval

`BoardActionEvalTest` runs 23 cases through `ChatService` with the offline models and the
in-memory board: each sets up tasks (due dates relative to today), sends one message and checks
the route (articles or board), the exact tool calls in order and how many failed, whether a
delete is pending (and confirms or rejects it), the board afterwards (count; title, status,
priority and due date) and a phrase in the reply. It writes `target/eval-board-report.md` and
every case must pass. Offline: **23/23**. The cases include two commands in one message, a
quoted title with "and" in it, unknown ids, a status the parser doesn't know ("blocked" → the
help text, no tool call) and three how-to questions that must not touch the board.

The cases test the parser on phrasings it was written for. A hosted model would handle far more
phrasings, and would be the thing to measure with `SPRING_PROFILES_ACTIVE=openai`. Tasks are
addressed by id only; "delete the old report" isn't understood offline.

## Run it

Needs Java 21 and Maven.

```bash
cd spring-ai-support-bot
mvn verify                      # 145 tests including both evals (no API key needed)
mvn spring-boot:run             # http://localhost:8080, offline models, no board
./scripts/smoke-test.sh         # health, articles, answer, follow-up, refusal, 400, command without a board
```

With a board:

```bash
# a board in memory
SUPPORT_BOT_BOARD_MODE=memory mvn spring-boot:run
BOARD=1 ./scripts/smoke-test.sh # also create, list, move and a confirmed delete through chat

# the real one: springboot-angular-tasks on 8090 (H2 by default), the bot on 8080
(cd ../springboot-angular-tasks/backend && mvn spring-boot:run -Dspring-boot.run.arguments=--server.port=8090) &
SUPPORT_BOT_BOARD_MODE=rest SUPPORT_BOT_BOARD_URL=http://localhost:8090 mvn spring-boot:run
```

CI runs the smoke test three ways: without a board, with the in-memory board, and against
springboot-angular-tasks built from this repo.

```bash
curl -s localhost:8080/api/chat -H 'content-type: application/json' \
     -d '{"question": "Can I restore a task after deleting it?"}'
```

```json
{
  "answer": "Deleting is permanent: there is no trash or undo, and the task cannot be restored afterwards [1]. Deleted tasks can only come back by restoring a backup, which also undoes every other change made since then [2].",
  "grounded": true,
  "citations": [
    {"number": 1, "source": "tasks-and-statuses.md", "title": "Tasks and statuses",
     "section": "Delete a task", "anchor": "delete-a-task", "score": 0.38},
    {"number": 2, "source": "deployment-and-data.md", "title": "Deployment, data and backups",
     "section": "Backups and restores", "anchor": "backups-and-restores", "score": 0.35}
  ],
  "retrieved": ["… the two above plus api-reference.md#endpoints (0.15): every section sent to the model …"]
}
```

A command:

```bash
curl -s localhost:8080/api/chat -H 'content-type: application/json' -d '{"question": "delete task 1"}'
```

```json
{
  "mode": "ACTION",
  "answer": "Task 1 “Old report” will be deleted once you confirm. Deleting can't be undone.",
  "grounded": false, "citations": [], "retrieved": [],
  "actions": [{"tool": "delete_task", "arguments": {"id": 1}, "ok": true, "result": "waiting for confirmation"}],
  "pending": {"id": "5b0c…", "tool": "delete_task", "taskId": 1, "title": "Old report", "expiresAt": "2027-01-02T21:15:00Z"}
}
```

```bash
curl -s localhost:8080/api/actions/5b0c…/confirm -H 'content-type: application/json' -d '{"approved": true}'
# {"actionId": "5b0c…", "approved": true, "deleted": true, "taskId": 1, "message": "Deleted task 1 “Old report”."}
```

With OpenAI:

```bash
SPRING_PROFILES_ACTIVE=openai OPENAI_API_KEY=sk-... mvn spring-boot:run
```

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/chat` | `{"question": "...", "history": [{"role": "USER"\|"ASSISTANT", "content": "..."}]}` → `mode` (`ANSWER` or `ACTION`), `answer`, `grounded`, `citations` (the sections the answer cites), `retrieved` (every section sent to the model, with its similarity score), `actions` (the tool calls that ran: `tool`, `arguments`, `ok`, `result`) and `pending` (a delete waiting for a yes, or null) |
| `POST` | `/api/actions/{id}/confirm` | `{"approved": true\|false}` → `deleted` and a `message`. 404 for an unknown, used or expired id |
| `GET` | `/api/articles` | The indexed articles with their section headings, the section count and `boardConnected` |
| `GET` | `/actuator/health` | Liveness/readiness |

Limits: `question` 1–500 characters, at most 10 history turns of up to 4,000 characters each.
Errors are RFC 7807 `application/problem+json`; validation errors add an `errors` map of field
→ message (for example `history[0].content`).

## Configuration

| Property (env) | Default | Purpose |
|---|---|---|
| `support-bot.llm` | `offline` | `offline` or `openai` (set by the `openai` profile) |
| `support-bot.knowledge` (`SUPPORT_BOT_KNOWLEDGE`) | `classpath:knowledge/*.md` | Articles to index, as a resource pattern (e.g. `file:/srv/help/*.md`) |
| `support-bot.top-k` | `4` | Sections retrieved per question |
| `support-bot.similarity-threshold` (`SUPPORT_BOT_SIMILARITY_THRESHOLD` with openai) | `0.15` (`0.3` with openai) | Sections below this score aren't used |
| `support-bot.max-section-chars` | `1200` | Longer sections are split at paragraphs |
| `support-bot.min-coverage` / `max-sentences` / `embedding-dimensions` | `0.4` / `2` / `1024` | Offline models |
| `SUPPORT_BOT_CHAT_MODEL` / `SUPPORT_BOT_EMBEDDING_MODEL` | `gpt-4o-mini` / `text-embedding-3-small` | OpenAI models (openai profile) |
| `support-bot.board.mode` (`SUPPORT_BOT_BOARD_MODE`) | `none` | `none`, `memory` or `rest` |
| `support-bot.board.url` (`SUPPORT_BOT_BOARD_URL`) | — | The board's base URL, required for `rest` |
| `support-bot.board.connect-timeout` / `read-timeout` | `2s` / `5s` | For `rest` |
| `support-bot.board.confirm-ttl` | `15m` | How long a delete waits for a yes |
| `PORT` | `8080` | HTTP port |

## Layout

| Path | Role |
|---|---|
| `knowledge/MarkdownSectionSplitter`, `KnowledgeBase` | Split the articles and index them at start-up (fails if there are none) |
| `ai/TextFeatures`, `HashingEmbeddingModel`, `ExtractiveChatModel` | Offline models |
| `chat/SupportPrompt` | The system prompt and the numbered-sections format (written by the service, parsed by the offline model) |
| `chat/SupportService` | Retrieval, follow-up queries, the `ChatClient` call and the citation check |
| `chat/IntentRouter`, `ChatService` | Question or command, and the entry point that sends each to the articles or the board |
| `board/TaskBoard`, `RestTaskBoard`, `InMemoryTaskBoard` | The board API, over HTTP or in memory |
| `board/BoardTools`, `ActionLog`, `PendingActions`, `BoardAgent` | The `@Tool` methods, what a request did, deletes waiting for a yes, and the agent |
| `ai/BoardCommandParser`, `BoardCommandModel` | Offline tool-calling model |
| `web/ChatController`, `ActionController`, `ApiExceptionHandler` | REST API and problem details |
| `config/AiConfig`, `BoardConfig`, `BoardAgentConfig`, `SupportBotProperties`, `BoardProperties` | Beans and `support-bot.*` settings |
| `src/test/resources/eval/questions.jsonl`, `board-cases.jsonl` | The eval sets |

## Next steps

1. **Tasks by title:** "delete the old report" should find the task (`list_tasks` then the
   id). The offline parser only knows ids; a hosted model can already chain the calls.
2. **pgvector:** `PgVectorStore` on PostgreSQL behind a profile, with a Testcontainers test and
   re-indexing only the articles that changed.
3. **Angular chat panel** with clickable citations, the tool calls and an Approve / Reject
   prompt for pending deletes, and a streaming endpoint (`ChatClient.stream()`).
4. **Pending actions across instances:** `PendingActions` is in memory, so a confirm must reach
   the instance that asked. A shared store (the database, or DynamoDB as in tasks-agent) would
   lift that.
