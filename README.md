# AI Portfolio Projects

Hands-on projects across Python, AI/LLM tooling (LangChain, LangGraph, RAG),
Java Spring Boot, Angular, React and AWS. Each project lives in its own folder
with its own README, tests and CI.

| Project | Stack | Description | Status |
|---|---|---|---|
| [rag-chatbot](rag-chatbot/) | Python, FastAPI, LangChain, pypdf | Chat with your PDFs: upload documents, ask questions, get answers with page citations. Works offline or with OpenAI. | ✅ MVP complete |
| springboot-angular-tasks | Java Spring Boot, Angular, AWS | Task manager with REST API and SPA, deployed on AWS | 🗓 Planned |
| react-lambda-dashboard | React, AWS Lambda, API Gateway | Serverless metrics dashboard | 🗓 Planned |
| langgraph-research-agent | Python, LangGraph | Multi-agent research assistant | 🗓 Planned |
| s3-glue-pipeline | Python, AWS S3, Glue | Batch data pipeline | 🗓 Planned |

## Repo conventions

- One top-level folder per project
- Work happens on feature branches, tracked by GitHub issues and merged via PRs
- Every project ships with tests that run in CI
- [PROGRESS.md](PROGRESS.md) tracks where work left off; [OPEN_SOURCE_IDEAS.md](OPEN_SOURCE_IDEAS.md) lists upstream issues worth contributing to
