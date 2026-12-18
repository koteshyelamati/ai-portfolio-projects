#!/usr/bin/env bash
# End-to-end check of a running stack through the nginx proxy:
#   SPA + deep-link fallback, then create -> move -> list -> delete a task via /api.
# Usage: scripts/smoke-test.sh [base-url]   (default http://localhost:8081)
# Works against docker compose (nginx) and the AWS stack (CloudFront), so it only relies
# on what both serve: the SPA at / and the API under /api.
set -euo pipefail

BASE="${1:-http://localhost:8081}"
TIMEOUT="${SMOKE_TIMEOUT:-120}"

fail() { echo "FAIL: $*" >&2; exit 1; }
pass() { echo "ok   $*"; }

# Wait until the SPA is served and the API behind the proxy is ready.
deadline=$((SECONDS + TIMEOUT))
until curl -fsS "$BASE/" >/dev/null 2>&1 \
      && curl -fsS "$BASE/api/tasks" >/dev/null 2>&1; do
  (( SECONDS < deadline )) || fail "stack at $BASE not ready after ${TIMEOUT}s"
  sleep 2
done
pass "stack is up at $BASE"

curl -fsS "$BASE/" | grep -q '<app-root' || fail "index.html missing <app-root>"
curl -fsS "$BASE/board/does-not-exist" | grep -q '<app-root' || fail "deep link did not fall back to index.html"
pass "SPA served with deep-link fallback"

title="smoke-$(date +%s)-$RANDOM"
headers=$(mktemp); trap 'rm -f "$headers"' EXIT
body=$(curl -fsS -D "$headers" -H 'content-type: application/json' \
  -d "{\"title\":\"$title\",\"priority\":\"HIGH\",\"dueDate\":\"2000-01-01\"}" "$BASE/api/tasks")
id=$(sed -n 's/.*"id":\([0-9]*\).*/\1/p' <<<"$body")
[[ -n "$id" ]] || fail "create returned no id: $body"
grep -qi "^location: .*/api/tasks/$id" "$headers" || fail "Location header missing or wrong"
grep -q '"overdue":true' <<<"$body" || fail "past due date not flagged overdue: $body"
pass "created task $id (overdue flag set)"

body=$(curl -fsS -X PATCH -H 'content-type: application/json' -d '{"status":"DONE"}' "$BASE/api/tasks/$id/status")
grep -q '"status":"DONE"' <<<"$body" || fail "status not updated: $body"
grep -q '"overdue":false' <<<"$body" || fail "DONE task still overdue: $body"
pass "moved task $id to DONE"

curl -fsS "$BASE/api/tasks?status=DONE" | grep -q "\"$title\"" || fail "task missing from ?status=DONE"
pass "task listed under DONE"

code=$(curl -s -o /dev/null -w '%{http_code}' -H 'content-type: application/json' -d '{"title":""}' "$BASE/api/tasks")
[[ "$code" == 400 ]] || fail "blank title returned $code, want 400"
pass "validation errors pass through the proxy (400)"

curl -fsS -X DELETE "$BASE/api/tasks/$id" >/dev/null
code=$(curl -s -o /dev/null -w '%{http_code}' "$BASE/api/tasks/$id")
[[ "$code" == 404 ]] || fail "deleted task returned $code, want 404"
pass "deleted task $id"

echo "smoke test passed"
