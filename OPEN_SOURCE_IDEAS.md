# Open-source contribution ideas

Beginner-friendly issues in projects that use my stack. These are notes for picking
something up later — check the issue is still open and unassigned, and read the
project's CONTRIBUTING guide, before starting.

| Project | Issue | Stack | Why it's a good fit |
|---|---|---|---|
| awspring/spring-cloud-aws | [#1605 SendBatchOperationFailedException is created with empty message string](https://github.com/awspring/spring-cloud-aws/issues/1605) | Java, Spring Boot, AWS SQS | Labeled `status: ideal-for-contribution`; build a useful message from the failed batch entries (error code, sender fault) in `AbstractMessagingTemplate.handleFailedSendBatch` and add a unit test |
| angular/components | [#26261 mat-toolbar styles for h1, h2, … don't take precedence over mat-typography](https://github.com/angular/components/issues/26261) | Angular, Angular Material, SCSS | Labeled `good first issue`; CSS specificity fix in the toolbar theme, directly relevant to the Angular SPA for the task manager |
| langchain-ai/langchain-google | [#960 Integration tests should be async](https://github.com/langchain-ai/langchain-google/issues/960) | Python, LangChain, pytest | Labeled `good first issue` + `help wanted`; converting tests to `pytest-asyncio` builds on the LangChain testing patterns used in rag-chatbot |

_Last reviewed: 2026-12-16 via GitHub search (open, unassigned)._

## Previously listed

| Issue | Note |
|---|---|
| awspring/spring-cloud-aws #1144, #1149 | No longer in the project's open "ideal for contribution" list as of 2026-12-16 |
| langchain-ai/docs #6609 | No longer found among open issues as of 2026-12-16 |
