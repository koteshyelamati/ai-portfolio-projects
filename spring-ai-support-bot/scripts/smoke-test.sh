#!/usr/bin/env bash
# Smoke test against a running support bot (default http://localhost:8080):
# health, the article list, a grounded answer with a citation, a follow-up, a refusal and a 400.
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8080}"
fail() { echo "FAIL: $*" >&2; exit 1; }

chat() {
  curl -sS -o /tmp/support-bot-smoke.json -w '%{http_code}' -H 'content-type: application/json' \
       -d "$1" "$BASE_URL/api/chat"
}

field() { python3 -c "import json,sys; d=json.load(open('/tmp/support-bot-smoke.json')); print(eval(sys.argv[1], {'d': d}))" "$1"; }

for _ in $(seq 1 60); do
  curl -sf "$BASE_URL/actuator/health" >/dev/null && break
  sleep 1
done
curl -sf "$BASE_URL/actuator/health" | grep -q '"UP"' || fail "health is not UP"
echo "ok   health"

sections=$(curl -sf "$BASE_URL/api/articles" | python3 -c "import json,sys; print(json.load(sys.stdin)['sections'])")
[ "$sections" -gt 0 ] || fail "no sections indexed"
echo "ok   $sections sections indexed"

[ "$(chat '{"question": "Can I restore a task after deleting it?"}')" = 200 ] || fail "chat status"
[ "$(field "d['grounded']")" = True ] || fail "answer not grounded: $(cat /tmp/support-bot-smoke.json)"
[ "$(field "d['citations'][0]['anchor']")" = delete-a-task ] || fail "wrong citation"
echo "ok   grounded answer: $(field "d['answer']")"

[ "$(chat '{"question": "Can I undo it?", "history": [{"role": "USER", "content": "How do I delete a task?"}]}')" = 200 ] \
  || fail "follow-up status"
[ "$(field "d['grounded']")" = True ] || fail "follow-up not grounded"
echo "ok   follow-up: $(field "d['answer']")"

[ "$(chat '{"question": "What is the weather in Paris tomorrow?"}')" = 200 ] || fail "refusal status"
[ "$(field "d['grounded']")" = False ] || fail "off-topic question was answered"
echo "ok   refusal"

[ "$(chat '{"question": ""}')" = 400 ] || fail "blank question was accepted"
[ "$(field "d['errors']['question']")" = "must not be blank" ] || fail "no field error"
echo "ok   validation"

echo "Smoke test passed against $BASE_URL"
