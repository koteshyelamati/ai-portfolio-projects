# Spring AI support bot

A support assistant for the [task board](../springboot-angular-tasks/), built with
Spring Boot 3.5 and Spring AI 1.1. It answers questions from a set of help articles with
retrieval-augmented generation and cites the sections it used, so every claim links back to
an article. It's the Java side of this repo's LLM work: [rag-chatbot](../rag-chatbot/) and
[tasks-agent](../tasks-agent/) are the Python side.

**Status:** 🚧 In progress. Day 1 (2027-01-01) is done: the articles, retrieval, answers with
checked citations, the REST API, offline models and an eval in CI. Next: tool calls into the
task board API, a pgvector store and an Angular chat panel.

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
POST /api/chat → { answer, grounded, citations, retrieved }
```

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
two small models written for this project:

| Model | What it does |
|---|---|
| `HashingEmbeddingModel` (Spring AI `EmbeddingModel`) | Stemmed words and word pairs hashed into 1,024 signed dimensions, weighted by `1 + log(tf)` and by IDF learned from the articles at start-up (`fit`). The section heading counts twice. Words the articles don't contain are dropped from queries, and a query of only unknown words gets a reserved dimension, so it scores 0 against everything instead of crashing the store on a zero vector. |
| `ExtractiveChatModel` (Spring AI `ChatModel`) | Reads the numbered sections back out of the prompt, scores each sentence by the IDF weight of the question terms it covers (heading terms at half weight), and answers with the best one or two sentences, each cited. Below 40% coverage it says it couldn't find the answer. It never writes words that aren't in a section. |

With `SPRING_PROFILES_ACTIVE=openai` and `OPENAI_API_KEY` set, Spring AI's OpenAI
auto-configuration supplies `gpt-4o-mini` and `text-embedding-3-small` instead; the rest of the
app is unchanged. That setting is wired and tested (`AiConfigTest`), but hasn't been run
against the API, since there is no key here.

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

## Run it

Needs Java 21 and Maven.

```bash
cd spring-ai-support-bot
mvn verify                      # 48 tests including the eval (no API key needed)
mvn spring-boot:run             # http://localhost:8080, offline models
./scripts/smoke-test.sh         # health, articles, answer, follow-up, refusal, 400
```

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

With OpenAI:

```bash
SPRING_PROFILES_ACTIVE=openai OPENAI_API_KEY=sk-... mvn spring-boot:run
```

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/chat` | `{"question": "...", "history": [{"role": "USER"\|"ASSISTANT", "content": "..."}]}` → answer, `grounded`, `citations` (the sections the answer cites), `retrieved` (every section sent to the model, with its similarity score) |
| `GET` | `/api/articles` | The indexed articles with their section headings, and the section count |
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
| `PORT` | `8080` | HTTP port |

## Layout

| Path | Role |
|---|---|
| `knowledge/MarkdownSectionSplitter`, `KnowledgeBase` | Split the articles and index them at start-up (fails if there are none) |
| `ai/TextFeatures`, `HashingEmbeddingModel`, `ExtractiveChatModel` | Offline models |
| `chat/SupportPrompt` | The system prompt and the numbered-sections format (written by the service, parsed by the offline model) |
| `chat/SupportService` | Retrieval, follow-up queries, the `ChatClient` call and the citation check |
| `web/ChatController`, `ApiExceptionHandler` | REST API and problem details |
| `config/AiConfig`, `SupportBotProperties` | Model and vector store beans, `support-bot.*` settings |
| `src/test/resources/eval/questions.jsonl` | The eval set |

## Next steps

1. **Tools:** Spring AI `@Tool` methods over the springboot-angular-tasks REST API ("what's
   overdue?", "move task 3 to done"), with deletes that need a confirmation, like tasks-agent.
2. **pgvector:** `PgVectorStore` on PostgreSQL behind a profile, with a Testcontainers test and
   re-indexing only the articles that changed.
3. **Angular chat panel** with clickable citations, and a streaming endpoint (`ChatClient.stream()`).
