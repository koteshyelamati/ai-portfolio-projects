# react-lambda-dashboard

Serverless metrics dashboard: producers send events to an API Gateway HTTP API,
Python Lambda functions store them in DynamoDB and aggregate them on read, and a
React app charts them.

```
producers ──SigV4 POST /events──▶ API Gateway (HTTP API) ──▶ IngestFunction ──▶ DynamoDB
React app ──GET /metrics/...───▶ API Gateway (HTTP API) ──▶ QueryFunction  ──▶ (Query by name + time range)
```

| Part | Stack | Docs |
|---|---|---|
| [backend/](backend/) | Python 3.13, AWS Lambda, API Gateway HTTP API, DynamoDB, AWS SAM, pytest + moto | API, data model, deploy |
| [frontend/](frontend/) | React 19, TypeScript, Vite, Vitest + Testing Library | features, local dev |

![Dashboard](frontend/docs/dashboard.png)

## Quick start (no AWS account needed)

```bash
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
python -m devserver --seed            # handlers + in-memory DynamoDB on :3001
cd ../frontend && npm ci && npm run dev   # http://localhost:5173
```

## Status

- ✅ Metrics API: ingest, list, summary, series; SAM template; 84 tests; CI with cfn-lint
- ✅ Dashboard: controls, KPIs, chart, URL state; 30 tests; CI (lint, typecheck, test, build)
- 🗓 Next: deploy workflow (OIDC → `sam deploy`, S3 + CloudFront for the SPA), dimension filters
  (e.g. `region`), auto-refresh, a small Python producer SDK with SigV4 signing
