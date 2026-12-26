# spring-kafka-orders

An event-driven order service in **Spring Boot 3.5 / Java 21**. Orders are placed over REST;
every change is written together with an event in a **transactional outbox**, relayed to
**Kafka**, and picked up by an **idempotent payment consumer** that confirms or declines the
order — which in turn publishes the next event. Records that can't be processed end up on a
**dead-letter topic**.

```mermaid
flowchart LR
    client([client]) -- "POST /orders<br/>Idempotency-Key" --> api[REST API]
    api -- "one transaction" --> db[(orders + outbox)]
    relay[Outbox relay<br/>scheduled] -- "unsent rows, id order<br/>FOR UPDATE" --> db
    relay -- "key = orderId" --> topic[[orders.events]]
    topic --> pay[Payment consumer]
    pay -- "processed_events + order change<br/>+ outbox row, one transaction" --> db
    pay -. "retries exhausted /<br/>invalid record" .-> dlt[[orders.events.DLT]]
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

## API

| Method | Path | Result |
|---|---|---|
| `POST` | `/orders` | `201` + `Location`; `200` replay; `400` field errors; `422` key reused |
| `GET` | `/orders/{id}` | `200`; `404` |
| `GET` | `/orders?status=&page=&size=` | newest first, `size` ≤ 100 |
| `POST` | `/orders/{id}/cancel` | body `{"reason": "..."}` optional; `409` if already cancelled |
| `GET` | `/actuator/health/{liveness,readiness}` | probes |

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

Then `scripts/smoke-test.sh [base-url]` places an order, checks the idempotent retry, waits for
the payment consumer to confirm it and cancels it.

### Configuration

| Property / env | Default | |
|---|---|---|
| `KAFKA_BOOTSTRAP_SERVERS` | `localhost:9092` | |
| `SPRING_PROFILES_ACTIVE=postgres` + `DATABASE_URL`, `DATABASE_USERNAME`, `DATABASE_PASSWORD` | H2 in memory | |
| `orders.topic` | `orders.events` | DLT is `<topic>.DLT` |
| `orders.outbox.batch-size` / `poll-interval` / `send-timeout` | `100` / `500ms` / `10s` | |
| `orders.outbox.relay-enabled`, `orders.payments.consumer-enabled` | `true` | run relay and consumer in separate deployments if wanted |
| `orders.payments.decline-above` / `max-retries` / `retry-interval` | `10000.00` / `3` / `1s` | |

## Tests

| Test | Covers |
|---|---|
| `OrderTest`, `PlaceOrderCommandTest` | totals, validation, the transition table, request fingerprints |
| `OrderRepositoryTest` | Flyway schema + JPA mapping on H2 |
| `OrderControllerTest` | every endpoint, problem details, idempotent replay, 422 on reuse, 4 concurrent requests with one key → 1 order |
| `OutboxRelayTest` | key/headers, mark-after-ack, stop at the first failure, error truncation |
| `PaymentHandlerTest`, `PaymentConsumerParseTest` | confirm / decline / skip / duplicate, rollback on failure, strict parsing |
| `OrderFlowKafkaTest` | embedded broker: place → relay → payment → `ORDER_CONFIRMED`; declined; redelivery handled once; poison record → DLT and the consumer keeps going |
| `PostgresSchemaTest` | PostgreSQL 16 (Testcontainers): schema, round trip, relay lock waiting |

CI (`.github/workflows/spring-kafka-orders.yml`) runs `mvn verify` and the Compose smoke test.

## Status

Day 1 (2026-12-26): domain, API, outbox + relay, idempotent consumer with DLT, local runner,
Compose stack, CI. Next: an AWS deploy (ECS Fargate + RDS + Amazon MSK Serverless with IAM
auth), outbox housekeeping (delete sent rows after a retention period), and metrics for outbox
lag and DLT volume.
