"""Smoke test for a running tasks-agent: health, chat, streaming and the confirm flow.

    python scripts/smoke_test.py http://localhost:8000                 # local uvicorn
    python scripts/smoke_test.py https://<id>.cloudfront.net --panel   # deployed stack
    python scripts/smoke_test.py "$FUNCTION_URL" --expect-forbidden    # direct URL: 403 without the header

The confirm checks create one task named "smoke test <tag>", reject its delete, then approve
it, so the board ends as it started. Checks use tool results, not reply wording, so they hold
for the offline model and a real LLM. Exits 1 on the first failed check.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from typing import Any

import httpx


class SmokeFailure(AssertionError):
    pass


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def events(response: httpx.Response) -> list[tuple[str, dict[str, Any]]]:
    check(response.status_code == 200, f"{response.request.url.path}: HTTP {response.status_code} {response.text[:200]}")
    check(response.headers.get("content-type", "").startswith("text/event-stream"), "not an event stream")
    out = []
    for block in response.text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in fields:
            out.append((fields["event"], json.loads(fields.get("data", "{}"))))
    return out


class Smoke:
    def __init__(self, base_url: str, headers: dict[str, str], timeout: float = 60) -> None:
        self.http = httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=timeout)
        self.passed: list[str] = []

    def ok(self, name: str) -> None:
        self.passed.append(name)
        print(f"ok  {name}")

    def chat(self, message: str) -> dict[str, Any]:
        response = self.http.post("/chat", json={"message": message})
        check(response.status_code == 200, f"/chat: HTTP {response.status_code} {response.text[:200]}")
        return response.json()

    def stream(self, path: str, body: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
        return events(self.http.post(path, json=body, headers={"Accept": "text/event-stream"}))

    # ------------------------------------------------------------------ checks
    def health(self) -> None:
        response = self.http.get("/healthz")
        check(response.status_code == 200 and response.json() == {"status": "ok"}, f"/healthz: {response.status_code}")
        self.ok("healthz")

    def read_only_chat(self) -> None:
        body = self.chat("what is overdue?")
        check(isinstance(body.get("reply"), str) and body["reply"], "empty reply")
        check(body.get("pending") == [], "a read-only request paused")
        check(any(c["name"] == "list_tasks" for c in body["tool_calls"]), "no list_tasks call")
        self.ok("chat")

    def streamed_chat(self) -> None:
        got = self.stream("/chat/stream", {"message": "show my tasks"})
        names = [name for name, _ in got]
        check(names and names[-1] == "done", f"stream ended with {names[-1:]}")
        check("tool_call" in names and "tool_result" in names, f"no tool events in {names}")
        self.ok("chat/stream")

    def confirm_flow(self, tag: str) -> None:
        created = self.chat(f"add a task to smoke test {tag}")
        results = [c["result"] for c in created["tool_calls"] if c["name"] == "create_task"]
        check(results and "created" in results[0], f"create_task did not run: {created['tool_calls']}")
        task_id = results[0]["created"]["id"]
        self.ok(f"created task #{task_id}")

        paused = self.stream("/chat/stream", {"message": f"delete task {task_id}"})
        name, data = paused[-1]
        check(name == "confirm_required", f"delete did not pause: {[n for n, _ in paused]}")
        check([p["args"].get("task_id") for p in data["pending"]] == [task_id], f"pending: {data['pending']}")
        rejected = self.stream(f"/chat/{data['thread_id']}/confirm/stream", {"approved": False})
        check(rejected[-1][0] == "done", "rejected run did not finish")
        check(
            any(n == "tool_result" and d["result"].get("error") == "rejected" for n, d in rejected),
            "no rejected tool result",
        )
        shown = self.chat(f"show task {task_id}")
        check(
            any(c["name"] == "get_task" and c["result"].get("id") == task_id for c in shown["tool_calls"]),
            f"task #{task_id} is gone after a rejected delete",
        )
        self.ok("reject keeps the task")

        paused = self.chat(f"delete task {task_id}")
        check(paused["pending"] and paused["thread_id"], "JSON delete did not pause")
        done = self.http.post(f"/chat/{paused['thread_id']}/confirm", json={"approved": True})
        check(done.status_code == 200, f"confirm: HTTP {done.status_code}")
        deleted = [c["result"] for c in done.json()["tool_calls"] if c["name"] == "delete_task"]
        check(deleted == [{"deleted": task_id}], f"delete result: {deleted}")
        again = self.http.post(f"/chat/{paused['thread_id']}/confirm", json={"approved": True})
        check(again.status_code == 404, f"second confirm: HTTP {again.status_code}, expected 404")
        self.ok("approve deletes once")

    def panel(self) -> None:
        response = self.http.get("/")
        check(response.status_code == 200 and "<div id=\"root\"" in response.text, f"panel: HTTP {response.status_code}")
        self.ok("panel")

    def forbidden(self) -> None:
        response = httpx.post(f"{self.http.base_url}/chat", json={"message": "hi"}, timeout=30)
        check(response.status_code == 403, f"/chat without the origin header: HTTP {response.status_code}, expected 403")
        self.ok("origin header required")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("url", help="base URL of the agent (or the CloudFront site)")
    parser.add_argument("--origin-secret", help="send X-Origin-Verify, for a direct function URL")
    parser.add_argument("--panel", action="store_true", help="also check that / serves the web panel")
    parser.add_argument("--expect-forbidden", action="store_true", help="only check that /chat refuses requests without the header")
    parser.add_argument("--read-only", action="store_true", help="skip the create / delete checks")
    args = parser.parse_args(argv)

    headers = {"X-Origin-Verify": args.origin_secret} if args.origin_secret else {}
    smoke = Smoke(args.url, headers)
    try:
        smoke.health()
        if args.expect_forbidden:
            smoke.forbidden()
            return 0
        smoke.read_only_chat()
        smoke.streamed_chat()
        if not args.read_only:
            smoke.confirm_flow(uuid.uuid4().hex[:8])
        if args.panel:
            smoke.panel()
    except (SmokeFailure, httpx.HTTPError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    print(f"{len(smoke.passed)} checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
