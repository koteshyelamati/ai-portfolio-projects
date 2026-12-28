# spring-kafka-orders

An event-driven order service in **Spring Boot 3.5 / Java 21**. Orders are placed over REST;
every change is written together with an event in a **transactional outbox**, relayed to
**Kafka**, and picked up by an **idempotent payment consumer** that confirms or declines the
order — which in turn publishes the next event. A second consumer group keeps a **read-model
projection** that drops stale snapshots. Records that can't be processed end up on a
**dead-letter topic**, where an operator can inspect and **replay** them. Old bookkeeping rows are
**cleaned up in batches**, and outbox lag, payment outcomes and DLT volume are exported to
**Prometheus** (and to **CloudWatch** on AWS). It deploys to **ECS Fargate + Amazon MSK
Serverless (IAM auth) + RDS PostgreSQL** from GitHub Actions through an OIDC role.

```mermaid
flowchart LR
    client([client]) -- "POST /orders<br/>Idempotency-Key" --> api[REST API]
    api -- "one transaction" --> db[(orders + outbox)]
    relay[Outbox relay<br/>scheduled] -- "unsent rows, id order<br/>FOR UPDATE" --> db
    relay -- "key = orderId" --> topic[[orders.events]]
    topic --> pay[Payment consumer]
    pay -- "processed_events + order change<br/>+ outbox row, one transaction" --> db
    topic --> proj[Projection consumer]
    proj -- "newer orderVersion only" --> view[(order_summaries)]
    pay -. "retries exhausted /<br/>invalid record" .-> dlt[[orders.events.DLT]]
    proj -.-> dlt
    ops([operator]) -- "POST /admin/dlt/replay" --> dlt
    dlt -. "re-published once,<br/>same key + eventId" .-> topic
```

## Why the outbox

Writing to the database and then sending to Kafka is two systems with no shared transaction:
a crash between the two loses the event, and sending first can publish a change that then
rolls back. Here the order change and its `outbox` row commit together, and a relay sends
the rows afterwards:

- rows go out **in id order** and are marked sent **only after the broker acks**; a batch stops
  at the first failure, so a later event for an order can't overtake an earlier one
- rows are read `FOR UPDATE` (without `SKIP LOCKED`): a second relay instance waits for the first
  one's batch and then skips what it sent (checked on PostgreSQL in `PostgresSchemaTest`)
- delivery is **at-least-once** — a crash after the ack but before the commit resends a row —
  so consumers de-duplicate on `eventId`
- the Kafka key is the order id, so all events for one order land on one partition, in order

## Idempotency, both ends

- **API**: `POST /orders` takes an optional `Idempotency-Key`. A retry with the same key and an
  equivalent body (prices compared numerically, ids trimmed, currency case-insensitive) returns
  the original order with `200` and `Idempotent-Replayed: true`; the same key with a different
  body is `422`. Concurrent requests with one key create one order (the loser of the unique-key
  race re-reads the winner).
- **Consumer**: the payment handler inserts `(consumer, eventId)` into `processed_events` in the
  same transaction as the order change and its outbox row. A redelivered event finds the row
  and does nothing; a failed attempt rolls the row back so the retry runs again.

## Events

Topic `orders.events` (3 partitions), key = order id, headers `eventId` and `eventType`.
The value is a full snapshot of the order after the change, so consumers never call back:

```json
{
  "eventId": "0c29de68-2aac-4dfe-8380-82d09364b05f",
  "type": "ORDER_PLACED",
  "orderId": "78353ca1-977b-40b4-9754-d8603f835c00",
  "orderVersion": 0,
  "customerId": "cust-1",
  "status": "PLACED",
  "currency": "EUR",
  "total": 9.00,
  "lines": [{ "sku": "SKU-1", "quantity": 2, "unitPrice": 4.50 }],
  "cancelReason": null,
  "occurredAt": "2026-12-26T20:57:43.512Z"
}
```

| Type | Written when |
|---|---|
| `ORDER_PLACED` | `POST /orders` creates an order |
| `ORDER_CONFIRMED` | the payment consumer captures payment |
| `ORDER_CANCELLED` | `POST /orders/{id}/cancel`, or payment declined (`cancelReason: "payment declined"`) |

`orderVersion` is the order's version after the change; a consumer that keeps a projection can
drop snapshots older than the one it has. Unknown fields are ignored by the consumer, so new
fields can be added without breaking it.

### Payment consumer and the DLT

The consumer (group `orders-payments`) handles `ORDER_PLACED`: orders up to
`orders.payments.decline-above` (default 10 000.00) are confirmed, larger ones cancelled with
`payment declined`. An order the customer already cancelled is skipped.

Errors are retried `orders.payments.max-retries` times with `retry-interval` between attempts,
then published to `orders.events.DLT` on the same partition with Spring Kafka's
`kafka_dlt-*` headers (original topic/offset, exception class and message), and the consumer
moves on. Records that can never succeed — unreadable JSON, missing ids, an unknown event type,
an `eventId` header that disagrees with the payload, an order that doesn't exist — skip the
retries.

### Order projection

The consumer group `orders-projection` keeps `order_summaries`, one row per order, from the
event snapshots, and serves `GET /customers/{customerId}/orders`. It locks the row and applies a
snapshot only if its `orderVersion` is **newer** than the stored one; an older or equal version
(a redelivery, a late record, a DLT replay that another group already handled) is dropped and
counted as `STALE`. Events for one order share a partition, so in normal operation they arrive in
order — the version check is for what at-least-once delivery adds. The view is eventually
consistent: an order shows up once its event has been relayed and projected.

### Dead-letter replay

A record lands on `orders.events.DLT` once per consumer group that gave up on it (the listing
shows which). After the cause is fixed:

```bash
# list (Authorization needed; the endpoints only exist when orders.admin.token is set)
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" 'localhost:8080/admin/dlt?partition=1&offset=0&limit=20'
# re-publish one record to the topic it came from
curl -s -X POST -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' \
  localhost:8080/admin/dlt/replay -d '{"partition":1,"offset":4}'
```

- each listed record has its key, value (cut at 2 000 chars), `eventId`/`eventType`, original
  topic/partition/offset/group, exception class (the cause, not Spring's wrapper) and message,
  and `replayedAt` if it was replayed
- the replay re-sends the record with the **same key, value, `eventId` and `eventType`** headers
  plus `replayedFromDlt: <partition>/<offset>`, and waits for the broker's ack
- each DLT record is replayed **at most once**: a `dlt_replays` row keyed by its position is
  inserted before the send and committed after the ack, so a failed send stays replayable, a
  second replay is `409` (with `replayedAt`), and two concurrent replays publish once
- every consumer group reads the replayed record: payments skip it if the `eventId` was already
  processed, the projection drops it if the snapshot is stale
- the token must be at least 16 characters (startup fails otherwise) and is compared in constant
  time; without a token `/admin/**` is a plain `404`

## Operations

### Housekeeping

Every hour (`orders.housekeeping.*`) sent outbox rows older than 7 days and `processed_events`
rows older than 30 days are deleted, `batch-size` (1 000) rows per transaction — select the ids,
delete those ids — so a large backlog never holds long locks the relay needs. Unsent outbox rows
are never deleted, however old. Keep `processed-events-retention` longer than any window in which
a record can be redelivered or replayed, or a late duplicate would be handled again.

### Metrics

`/actuator/prometheus` exports the usual JVM, HTTP, Hikari and Kafka client meters plus:

| Meter | Tags | |
|---|---|---|
| `orders_outbox_unsent` | | outbox rows not yet sent |
| `orders_outbox_oldest_unsent_age_seconds` | | age of the oldest unsent row; alert on this, not on the count |
| `orders_outbox_sent_total`, `orders_outbox_send_failures_total` | `type` | relay results |
| `orders_payments_total` | `outcome` = `CONFIRMED`, `DECLINED`, `DUPLICATE`, `SKIPPED` | |
| `orders_projection_snapshots_total` | `result` = `APPLIED`, `STALE` | |
| `orders_dlt_published_total` | `exception` (simple class name) | counted after the DLT publish succeeded |
| `orders_dlt_replayed_total` | | |
| `orders_housekeeping_deleted_total` | `table` | |

The two outbox gauges are sampled every `orders.metrics.outbox-sample-interval` (10 s), so a
scrape never runs a query. Tag values come from enums and exception class names, so cardinality
is bounded.

## API

| Method | Path | Result |
|---|---|---|
| `POST` | `/orders` | `201` + `Location`; `200` replay; `400` field errors; `422` key reused |
| `GET` | `/orders/{id}` | `200`; `404` |
| `GET` | `/orders?status=&page=&size=` | newest first, `size` ≤ 100 |
| `POST` | `/orders/{id}/cancel` | body `{"reason": "..."}` optional; `409` if already cancelled |
| `GET` | `/customers/{customerId}/orders?limit=` | projection: summaries newest first (`limit` ≤ 100) + `countsByStatus` |
| `GET` | `/admin/dlt?partition=&offset=&limit=` | dead-letter records from `offset`, `nextOffset` for paging (token) |
| `POST` | `/admin/dlt/replay` | `{"partition": 1, "offset": 4}`; `404` unknown, `409` already replayed (token) |
| `GET` | `/actuator/health/{liveness,readiness}`, `/actuator/prometheus` | probes, metrics |

Errors are RFC 7807 problem details; validation errors list each field:

```json
{
  "type": "https://github.com/koteshyelamati/ai-portfolio-projects/tree/main/spring-kafka-orders#validation",
  "title": "Bad Request",
  "status": 400,
  "detail": "Request has invalid parameters",
  "errors": { "currency": "must be a 3-letter ISO 4217 code", "lines[0].quantity": "must be greater than or equal to 1" }
}
```

```bash
curl -s -X POST localhost:8080/orders -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: order-123' \
  -d '{"customerId":"cust-1","currency":"EUR","lines":[{"sku":"SKU-1","quantity":2,"unitPrice":4.50}]}'
```

## Running it

| How | Needs | Command |
|---|---|---|
| Tests | Java 21 | `mvn verify` (PostgreSQL test skipped without Docker) |
| Local, no Docker | Java 21 | `mvn spring-boot:test-run -Dspring-boot.run.main-class=com.kotesh.orders.LocalKafkaOrdersApplication` (in-process Kafka + H2) |
| Full stack | Docker | `docker compose up --build --wait` (PostgreSQL 16 + Kafka 3.9 KRaft + service) |
| AWS | an AWS account | see [deploy/DEPLOY.md](deploy/DEPLOY.md) |

Then `scripts/smoke-test.sh [base-url]` places an order, checks the idempotent retry, waits for
the payment consumer to confirm it and the projection to show it, checks the Prometheus meters
and (with `ADMIN_TOKEN` set — Compose uses `local-admin-token-change-me`) that `/admin/dlt` needs
the token, then cancels the order. For the Docker-free runner, start it with
`ORDERS_ADMIN_TOKEN=local-admin-token-change-me` to try the admin endpoints.

### Configuration

| Property / env | Default | |
|---|---|---|
| `KAFKA_BOOTSTRAP_SERVERS` | `localhost:9092` | |
| `SPRING_PROFILES_ACTIVE=postgres` + `DATABASE_URL`, `DATABASE_USERNAME`, `DATABASE_PASSWORD` | H2 in memory | |
| `orders.topic` | `orders.events` | DLT is `<topic>.DLT` |
| `orders.outbox.batch-size` / `poll-interval` / `send-timeout` | `100` / `500ms` / `10s` | |
| `orders.outbox.relay-enabled`, `orders.payments.consumer-enabled` | `true` | run relay and consumer in separate deployments if wanted |
| `orders.payments.decline-above` / `max-retries` / `retry-interval` | `10000.00` / `3` / `1s` | |
| `orders.projection.enabled` | `true` | |
| `ORDERS_ADMIN_TOKEN` (`orders.admin.token`) | unset | enables `/admin/dlt`; ≥ 16 chars |
| `orders.housekeeping.enabled` / `interval` / `batch-size` | `true` / `1h` / `1000` | |
| `orders.housekeeping.outbox-retention` / `processed-events-retention` | `7d` / `30d` | |
| `orders.metrics.outbox-sample-interval` | `10s` | |
| `orders.cloudwatch.enabled` / `namespace` / `step` | `false` / `spring-kafka-orders` / `1m` | push `orders.*` meters to CloudWatch (on in the `aws` profile, namespace from `ORDERS_METRICS_NAMESPACE`) |
| `SPRING_PROFILES_ACTIVE=postgres,aws` | | Amazon MSK with IAM auth: SASL_SSL + `AWS_MSK_IAM` for every Kafka client, credentials from the default AWS chain |

## On AWS

`deploy/template.yaml` is one CloudFormation stack: MSK Serverless (IAM auth only), RDS
PostgreSQL 16 with an RDS-managed password, an admin token generated in Secrets Manager, the
service on ECS Fargate behind an ALB (HTTPS when a certificate is given; `/actuator/prometheus`
is not exposed), and two alarms — outbox lag and no healthy task — to an SNS topic. The task
role may only use this service's two topics and two consumer groups and put metrics in the
stack's own namespace. `.github/workflows/spring-kafka-orders-deploy.yml` checks the templates
on every PR and, once `ORDERS_DEPLOY_ROLE_ARN` is set, builds the image, pushes it to ECR,
deploys the stack and runs the smoke test through the load balancer. Setup, costs and
operations: [deploy/DEPLOY.md](deploy/DEPLOY.md).

## Tests

| Test | Covers |
|---|---|
| `OrderTest`, `PlaceOrderCommandTest` | totals, validation, the transition table, request fingerprints |
| `OrderRepositoryTest` | Flyway schema + JPA mapping on H2 |
| `OrderControllerTest` | every endpoint, problem details, idempotent replay, 422 on reuse, 4 concurrent requests with one key → 1 order, customer orders validation, `/admin` 404 without a token |
| `OutboxRelayTest` | key/headers, mark-after-ack, stop at the first failure, error truncation, sent/failure counters |
| `PaymentHandlerTest`, `OrderEventParserTest` | confirm / decline / skip / duplicate, rollback on failure, strict parsing |
| `HousekeeperTest` | cut-off edges, never unsent rows, a backlog in several batches, separate processed-events retention |
| `OrdersMetricsTest` | lag sampling (empty outbox, failed sample keeps the last values, no negative age), DLT exception tag |
| `OrderProjectorTest` | first snapshot, newer replaces, late older / equal version dropped, listing and counts |
| `AdminTokenFilterTest`, `DeadLetterDescribeTest` | token check and challenge, `kafka_dlt-*` header decoding |
| `OrderFlowKafkaTest` | embedded broker: place → relay → payment → `ORDER_CONFIRMED`; declined; redelivery handled once; poison record → DLT and the consumer keeps going; projection reaches version 1; Prometheus scrape |
| `DeadLetterReplayKafkaTest` | embedded broker: failing payment step → DLT → listing → replay after the fix → confirmed; second replay 409; 404 / 400 / 401 |
| `PostgresSchemaTest` | PostgreSQL 16 (Testcontainers): schema, round trip, relay lock waiting, housekeeping deletes, projection lock |
| `AwsProfileTest` | the `aws` profile gives the producer, consumers and admin client SASL_SSL + `AWS_MSK_IAM`; the default profile stays plaintext; the IAM callback handler and login module load |
| `CloudWatchMetricsConfigTest` | what reaches `PutMetricData` (recording client): lag gauge as `orders.outbox.oldest.unsent.age.value` in **milliseconds**, tags as dimensions, only `orders.*` meters, registry only when enabled |
| `deploy/tests` (pytest) | template ↔ service: topic and group ARNs match `application.yml` and the `@KafkaListener`s, the alarm matches the published metric name and unit, one namespace everywhere, secrets only via Secrets Manager, security-group chain, hidden metrics endpoint; the bootstrap-brokers handler; deploy roles scoped to the stack; the workflow passes every required parameter |

81 Java tests (the 4 PostgreSQL ones are skipped without Docker, so 77 run locally) and 36
pytest checks on the deploy templates. CI (`.github/workflows/spring-kafka-orders.yml`) runs
`mvn verify` with Docker and the Compose smoke test; `spring-kafka-orders-deploy.yml` runs
`cfn-lint` and the template tests.

## Status

- Day 1 (2026-12-26): domain, API, outbox + relay, idempotent consumer with DLT, local runner,
  Compose stack, CI.
- Day 2 (2026-12-27): housekeeping, Prometheus metrics, DLT inspection and at-most-once replay,
  order projection with stale-snapshot dropping.
- Day 3 (2026-12-28): AWS — `aws` profile with MSK IAM auth, CloudWatch export of the service's
  meters, CloudFormation for ECS Fargate + MSK Serverless + RDS with outbox-lag and healthy-task
  alarms, OIDC deploy roles and workflow (skipped until a role is configured), DEPLOY.md.
- ✅ Complete.
