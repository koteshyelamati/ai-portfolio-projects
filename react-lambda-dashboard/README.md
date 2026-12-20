# react-lambda-dashboard

Serverless metrics dashboard: producers send events to an API Gateway HTTP API,
Python Lambda functions store them in DynamoDB and aggregate them on read, and a
React app charts them.

```
metrics_client ──SigV4 POST /events──▶ API Gateway (HTTP API) ──▶ IngestFunction ──▶ DynamoDB
React app (CloudFront + S3) ──GET /metrics/...──▶ API Gateway ──▶ QueryFunction ──▶ (Query by name + time range,
                                                                                    optional dimension filter)
```

| Part | Stack | Docs |
|---|---|---|
| [backend/](backend/) | Python 3.13, AWS Lambda, API Gateway HTTP API, DynamoDB, AWS SAM, pytest + moto | API, data model, deploy |
| [frontend/](frontend/) | React 19, TypeScript, Vite, Vitest + Testing Library | features, local dev |
| [producer/](producer/) | Python, botocore SigV4 | client for sending events: batching, retries, CLI, producer IAM policy |
| [deploy/](deploy/) | CloudFormation, GitHub Actions OIDC | [DEPLOY.md](deploy/DEPLOY.md): hosting stack, deploy role, workflow |

![Dashboard](frontend/docs/dashboard.png)

## Quick start (no AWS account needed)

```bash
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
python -m devserver --seed            # handlers + in-memory DynamoDB on :3001
cd ../frontend && npm ci && npm run dev   # http://localhost:5173

# send your own events to it
cd ../producer && pip install -e . && python -m metrics_client --endpoint http://127.0.0.1:3001 --no-sign orders 5 --dim region=eu-west-1
```

## Status

✅ Complete (2026-12-20). Not deployed from CI yet: the deploy job waits for an AWS role
to be configured (see [DEPLOY.md](deploy/DEPLOY.md)).

- ✅ Metrics API: ingest, list, summary, series, dimension values; `dimension=key:value` filters; SAM; 109 tests + cfn-lint
- ✅ Dashboard: controls, dimension picker, KPIs, chart with round gridlines, URL state, auto-refresh; 68 tests; CI
- ✅ Producer: `metrics_client` with SigV4, batching, retries, CLI; 37 tests; CI
- ✅ Deploy: S3 + CloudFront hosting, GitHub OIDC role scoped to the stacks, deploy workflow with smoke tests; 19 checks + cfn-lint
