#!/usr/bin/env bash
# End-to-end check against a running service (docker compose, spring-boot:test-run or AWS):
# place an order, wait for the payment consumer to confirm it via Kafka, check that a
# retried request with the same Idempotency-Key returns the same order, then cancel it.
#
#   scripts/smoke-test.sh [base-url]      (default http://localhost:8080)
set -euo pipefail

BASE="${1:-http://localhost:8080}"
TIMEOUT="${SMOKE_TIMEOUT:-60}"
KEY="smoke-$(date +%s)-$RANDOM"
BODY='{"customerId":"smoke","currency":"EUR","lines":[{"sku":"SMOKE-1","quantity":2,"unitPrice":4.50}]}'

fail() { echo "FAIL: $*" >&2; exit 1; }
field() { python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }

echo "Waiting for $BASE/actuator/health/readiness"
for _ in $(seq "$TIMEOUT"); do
  curl -fsS "$BASE/actuator/health/readiness" >/dev/null 2>&1 && break
  sleep 1
done
curl -fsS "$BASE/actuator/health/readiness" >/dev/null || fail "service not ready"

place() {
  curl -sS -o "$1" -w '%{http_code}' -X POST "$BASE/orders" \
    -H 'Content-Type: application/json' -H "Idempotency-Key: $KEY" -d "$BODY"
}

status=$(place /tmp/smoke-order.json)
[ "$status" = 201 ] || fail "POST /orders returned $status: $(cat /tmp/smoke-order.json)"
id=$(field id < /tmp/smoke-order.json)
echo "Placed order $id"

status=$(place /tmp/smoke-replay.json)
[ "$status" = 200 ] || fail "retry with the same Idempotency-Key returned $status"
[ "$(field id < /tmp/smoke-replay.json)" = "$id" ] || fail "retry returned a different order"
echo "Retry returned the same order"

for _ in $(seq "$TIMEOUT"); do
  state=$(curl -fsS "$BASE/orders/$id" | field status)
  [ "$state" = CONFIRMED ] && break
  sleep 1
done
[ "$state" = CONFIRMED ] || fail "order still $state after ${TIMEOUT}s (outbox relay or payment consumer not working)"
echo "Order confirmed by the payment consumer"

state=$(curl -fsS -X POST "$BASE/orders/$id/cancel" -H 'Content-Type: application/json' \
  -d '{"reason":"smoke test"}' | field status)
[ "$state" = CANCELLED ] || fail "cancel returned $state"
echo "Order cancelled"
echo "Smoke test passed"
