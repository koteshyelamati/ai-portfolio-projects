# Dashboard backend — Lambda + API Gateway + DynamoDB

Python 3.13 Lambda functions behind an API Gateway **HTTP API**, storing metric
events in one DynamoDB table. Deployed with AWS SAM (`template.yaml`).

## API

| Route | Function | Auth | Description |
|---|---|---|---|
| `POST /events` | `IngestFunction` | IAM (SigV4) | Store one event `{name, value, timestamp?, dimensions?}` or a batch `{"events": [...]}` (max 500, all-or-nothing) |
| `GET /metrics` | `QueryFunction` | none | Known metric names with `last_seen` |
| `GET /metrics/{name}/summary?from&to` | `QueryFunction` | none | `count`, `sum`, `avg`, `min`, `max` over the range (default: last 24 h, max 90 days) |
| `GET /metrics/{name}/series?from&to&bucket` | `QueryFunction` | none | Points per `minute` / `hour` / `day` bucket, empty buckets included (max 2000 points) |

Timestamps are ISO-8601 with an offset (`2026-12-19T10:00:00Z`); naive timestamps are rejected.
Errors are JSON: `{"error": "validation failed", "errors": {"events[1].value": "must be a finite number"}}`.

## Data model

| Item | PK | SK | Attributes |
|---|---|---|---|
| Event | `METRIC#<name>` | `<utc timestamp>#<id>` | `value` (Decimal), `dimensions`, `ttl` |
| Registry | `METRICS` | `<name>` | `last_seen` |

Fixed-width UTC timestamps make a time range one `Query ... BETWEEN`, not a scan.
Events expire through TTL after `RetentionDays`; registry rows don't expire.

## Layout

```
src/metrics_api/   models, aggregation, repository, http helpers, handlers  (what Lambda ships)
devserver/         local HTTP server: handlers + moto DynamoDB + demo data
events/            sample HTTP API v2 events for `sam local invoke`
tests/             pytest (moto) — models, aggregation, repository, handlers, template, dev server
template.yaml      SAM: HTTP API, two functions, table, log groups
```

## Develop

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q            # 84 tests
cfn-lint template.yaml
python -m devserver --seed     # http://127.0.0.1:3001, CORS for http://localhost:5173
```

## Deploy

```bash
sam build
sam deploy --guided            # set AllowedOrigin to the dashboard's URL
sam local invoke QueryFunction -e events/list-metrics.json   # needs Docker and a deployed table
```

The `ApiUrl` output is the frontend's `VITE_API_URL`. Producers send events with SigV4,
e.g. `awscurl --service execute-api -X POST -d @payload.json "$API_URL/events"`, using a
role allowed `execute-api:Invoke` on the `POST /events` route.
