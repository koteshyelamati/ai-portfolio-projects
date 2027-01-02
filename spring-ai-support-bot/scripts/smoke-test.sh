#!/usr/bin/env bash
# Smoke test against a running support bot (default http://localhost:8080):
# health, the article list, a grounded answer with a citation, a follow-up, a refusal and a 400.
# With BOARD=1 (bot started with SUPPORT_BOT_BOARD_MODE=memory) it also creates, lists, moves
# and deletes tasks through chat, confirming the delete through /api/actions/{id}/confirm.
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8080}"
BOARD="${BOARD:-0}"
OUT="$(mktemp)"
trap 'rm -f "$OUT"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

post() {
  curl -sS -o "$OUT" -w '%{http_code}' -H 'content-type: application/json' -d "$2" "$BASE_URL$1"
}
chat() { post /api/chat "$1"; }

field() { python3 -c "import json,sys; d=json.load(open(sys.argv[2])); print(eval(sys.argv[1], {'d': d}))" "$1" "$OUT"; }

for _ in $(seq 1 60); do
  curl -sf "$BASE_URL/actuator/health" >/dev/null && break
  sleep 1
done
curl -sf "$BASE_URL/actuator/health" | grep -q '"UP"' || fail "health is not UP"
echo "ok   health"

curl -sf -o "$OUT" "$BASE_URL/api/articles" || fail "articles"
[ "$(field "d['sections']")" -gt 0 ] || fail "no sections indexed"
echo "ok   $(field "d['sections']") sections indexed, board connected: $(field "d['boardConnected']")"

[ "$(chat '{"question": "Can I restore a task after deleting it?"}')" = 200 ] || fail "chat status"
[ "$(field "d['mode']")" = ANSWER ] || fail "question not routed to the articles"
[ "$(field "d['grounded']")" = True ] || fail "answer not grounded: $(cat "$OUT")"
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

if [ "$BOARD" != 1 ]; then
  [ "$(chat '{"question": "delete task 1"}')" = 200 ] || fail "command status"
  [ "$(field "d['mode']")" = ACTION ] && [ "$(field "len(d['actions'])")" = 0 ] || fail "command without a board"
  echo "ok   no board: $(field "d['answer']")"
  echo "Smoke test passed against $BASE_URL"
  exit 0
fi

[ "$(chat '{"question": "Add a task called \"Smoke test task\" due tomorrow with high priority"}')" = 200 ] || fail "create status"
[ "$(field "d['actions'][0]['tool']")" = create_task ] && [ "$(field "d['actions'][0]['ok']")" = True ] \
  || fail "create: $(cat "$OUT")"
id=$(field "d['actions'][0]['result'].split()[1]")
echo "ok   create: $(field "d['answer']")"

[ "$(chat '{"question": "show my tasks"}')" = 200 ] || fail "list status"
field "d['answer']" | grep -q "Smoke test task" || fail "new task not listed: $(cat "$OUT")"
echo "ok   list"

[ "$(chat "{\"question\": \"move task $id to in progress\"}")" = 200 ] || fail "move status"
[ "$(field "d['actions'][0]['result']")" = "task $id IN_PROGRESS" ] || fail "move: $(cat "$OUT")"
echo "ok   move: $(field "d['answer']")"

[ "$(chat "{\"question\": \"delete task $id\"}")" = 200 ] || fail "delete status"
action=$(field "d['pending']['id']")
[ -n "$action" ] || fail "no pending delete"
[ "$(post "/api/actions/$action/confirm" '{"approved": true}')" = 200 ] || fail "confirm status"
[ "$(field "d['deleted']")" = True ] || fail "not deleted: $(cat "$OUT")"
echo "ok   confirmed delete: $(field "d['message']")"
[ "$(post "/api/actions/$action/confirm" '{"approved": true}')" = 404 ] || fail "second confirm was accepted"
echo "ok   second confirm is 404"

[ "$(chat "{\"question\": \"show task $id\"}")" = 200 ] || fail "get status"
[ "$(field "d['actions'][0]['ok']")" = False ] || fail "task still there"
echo "ok   task is gone"

echo "Smoke test passed against $BASE_URL (with board)"
