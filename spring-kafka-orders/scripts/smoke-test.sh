#!/usr/bin/env bash
# End-to-end check against a running service (docker compose, spring-boot:test-run or AWS):
# place an order, wait for the payment consumer to confirm it via Kafka, check that a
# retried request with the same Idempotency-Key returns the same order, check the projection,
# the Prometheus meters and (if ADMIN_TOKEN is set) the dead-letter listing, then cancel it.
#
#   scripts/smoke-test.sh [base-url]      (default http://localhost:8080)
#   ADMIN_TOKEN=...                       (Compose default: local-admin-token-change-me)
#   SMOKE_METRICS=hidden                  behind the AWS load balancer, which answers 404 for
#                                         /actuator/prometheus: check that instead of the meters
set -euo pipefail

BASE="${1:-http://localhost:8080}"
TIMEOUT="${SMOKE_TIMEOUT:-60}"
KEY="smoke-$(date +%s)-$RANDOM"
CUSTOMER="smoke-$RANDOM$RANDOM"
BODY='{"customerId":"'"$CUSTOMER"'","currency":"EUR","lines":[{"sku":"SMOKE-1","quantity":2,"unitPrice":4.50}]}'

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

# The projection is a separate consumer group, so it may lag the order by a moment.
projected() {
  curl -fsS "$BASE/customers/$CUSTOMER/orders" | python3 -c '
import json, sys
body = json.load(sys.stdin)
order = next((o for o in body["orders"] if o["orderId"] == sys.argv[1]), None)
print(order["status"] if order else "MISSING")' "$id"
}
for _ in $(seq "$TIMEOUT"); do
  view=$(projected)
  [ "$view" = CONFIRMED ] && break
  sleep 1
done
[ "$view" = CONFIRMED ] || fail "projection shows $view for order $id"
echo "Projection shows the order as CONFIRMED"

if [ "${SMOKE_METRICS:-visible}" = hidden ]; then
  status=$(curl -sS -o /dev/null -w '%{http_code}' "$BASE/actuator/prometheus")
  [ "$status" = 404 ] || fail "/actuator/prometheus should be hidden but returned $status"
  echo "Prometheus endpoint is not public"
else
  metrics=$(curl -fsS "$BASE/actuator/prometheus")
  for meter in 'orders_outbox_sent_total{type="ORDER_PLACED"}' 'orders_payments_total{outcome="CONFIRMED"}' \
               'orders_projection_snapshots_total{result="APPLIED"}' 'orders_outbox_unsent ' 'orders_outbox_oldest_unsent_age_seconds '; do
    grep -qF "$meter" <<<"$metrics" || fail "/actuator/prometheus has no $meter"
  done
  echo "Prometheus meters present"
fi

if [ -n "${ADMIN_TOKEN:-}" ]; then
  status=$(curl -sS -o /dev/null -w '%{http_code}' "$BASE/admin/dlt")
  [ "$status" = 401 ] || fail "/admin/dlt without a token returned $status"
  curl -fsS -H "Authorization: Bearer $ADMIN_TOKEN" "$BASE/admin/dlt?partition=0" | field topic >/dev/null \
    || fail "/admin/dlt with the token failed"
  echo "Dead-letter listing needs the token and works with it"
fi

state=$(curl -fsS -X POST "$BASE/orders/$id/cancel" -H 'Content-Type: application/json' \
  -d '{"reason":"smoke test"}' | field status)
[ "$state" = CANCELLED ] || fail "cancel returned $state"
echo "Order cancelled"
echo "Smoke test passed"
