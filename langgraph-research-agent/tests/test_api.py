import json

import pytest
from fastapi.testclient import TestClient

from research_agent.api import create_app, format_sse
from research_agent.config import Settings
from research_agent.graph import build_graph
from research_agent.llm import OfflineLLM
from research_agent.search import OfflineSearch

from .fakes import FlakyWriterLLM, ScriptedLLM


@pytest.fixture
def client():
    settings = Settings()
    return TestClient(create_app(settings, build_graph(OfflineLLM(), OfflineSearch(), settings)))


def parse_sse(text):
    events = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], int(fields["id"]), json.loads(fields["data"])))
    return events


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "llm": "offline", "search": "offline", "fetch_pages": False}


def test_research_returns_report_and_numbered_sources(client):
    res = client.post("/research", json={"question": "  What is RAG?  "})
    assert res.status_code == 200
    run = res.json()
    assert run["status"] == "done" and len(run["run_id"]) == 32
    body = run["result"]
    assert body["question"] == "What is RAG?"
    assert body["approved"] is True
    assert body["revisions"] == 1
    assert body["subquestions"][0] == "What is RAG?"
    assert "## Sources" in body["report"]
    assert [s["n"] for s in body["sources"]] == list(range(1, len(body["sources"]) + 1))
    assert any(s["cited"] for s in body["sources"])
    for s in body["sources"]:
        assert (f"[{s['n']}]" in body["answer"]) is s["cited"]


@pytest.mark.parametrize("payload", [{}, {"question": "  "}, {"question": "hi"}, {"question": "x" * 501}, {"question": 5}])
def test_research_validates_the_question(client, payload):
    assert client.post("/research", json=payload).status_code == 422


class Boom:
    def invoke(self, *args, **kwargs):
        raise RuntimeError("secret internal detail")

    def stream(self, *args, **kwargs):
        yield {"planner": {"subquestions": ["a"]}}
        raise RuntimeError("secret internal detail")


def test_research_hides_internal_errors():
    client = TestClient(create_app(Settings(), Boom()))
    res = client.post("/research", json={"question": "What is RAG?"})
    assert res.status_code == 500
    assert "secret" not in res.text


def test_stream_emits_node_events_then_done(client):
    res = client.post("/research/stream", json={"question": "What is RAG?"})
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    assert res.headers["cache-control"] == "no-cache"
    events = parse_sse(res.text)
    assert [i for _, i, _ in events] == list(range(len(events)))
    nodes = [d["node"] for e, _, d in events if e == "node"]
    assert nodes[0] == "planner"
    assert nodes.count("researcher") == 3
    assert nodes[-3:] == ["writer", "critic", "finalize"]
    kind, _, done = events[-1]
    assert kind == "done"
    assert done["approved"] is True and "## Sources" in done["report"]


def test_stream_shows_rewrites():
    from research_agent.state import Critique

    settings = Settings()
    llm = ScriptedLLM(reviews=[Critique(approved=False, feedback="add detail"), Critique(approved=True)])
    client = TestClient(create_app(settings, build_graph(llm, OfflineSearch(), settings)))
    events = parse_sse(client.post("/research/stream", json={"question": "What is RAG?"}).text)
    critics = [d for e, _, d in events if e == "node" and d["node"] == "critic"]
    assert [c["approved"] for c in critics] == [False, True]
    assert critics[0]["feedback"] == "add detail"
    assert events[-1][2]["revisions"] == 2


def test_stream_reports_failures_as_an_error_event():
    client = TestClient(create_app(Settings(), Boom()))
    events = parse_sse(client.post("/research/stream", json={"question": "What is RAG?"}).text)
    assert [e for e, _, _ in events] == ["run", "node", "error"]
    assert "secret" not in json.dumps(events)


def test_format_sse_keeps_multiline_text_on_one_data_line():
    text = format_sse("node", {"draft": "a\n\nb"}, 3)
    assert text == 'event: node\nid: 3\ndata: {"draft": "a\\n\\nb"}\n\n'


# ------------------------------------------------------------ runs and plan review
def test_get_run_returns_the_finished_result(client):
    run = client.post("/research", json={"question": "What is RAG?"}).json()
    res = client.get(f"/research/{run['run_id']}")
    assert res.status_code == 200
    assert res.json() == run


@pytest.mark.parametrize("run_id, status", [("0" * 32, 404), ("bad id!", 422), ("x" * 65, 422)])
def test_unknown_or_malformed_run_ids(client, run_id, status):
    assert client.get(f"/research/{run_id}").status_code == status


def test_plan_review_over_http(client):
    paused = client.post("/research", json={"question": "What is RAG?", "review_plan": True}).json()
    assert paused["status"] == "awaiting_plan"
    assert paused["result"] is None
    run_id = paused["run_id"]

    assert client.post(f"/research/{run_id}/resume").status_code == 409  # waiting for a person, not stuck
    for bad in ({}, {"approve": False}, {"subquestions": ["  "]}, {"subquestions": ["x" * 301]}):
        assert client.post(f"/research/{run_id}/plan", json=bad).status_code == 422, bad
    assert client.get(f"/research/{run_id}").json()["status"] == "awaiting_plan"

    res = client.post(f"/research/{run_id}/plan", json={"subquestions": ["What is Server-Sent Events?"]})
    assert res.status_code == 200
    done = res.json()
    assert done["status"] == "done"
    assert done["subquestions"] == ["What is Server-Sent Events?"]
    assert any(s["url"].endswith("/sse") for s in done["result"]["sources"])

    again = client.post(f"/research/{run_id}/plan", json={"approve": True})
    assert again.status_code == 409
    assert "done" in again.json()["detail"]


def test_plan_review_over_sse(client):
    events = parse_sse(client.post("/research/stream", json={"question": "What is RAG?", "review_plan": True}).text)
    assert [e for e, _, _ in events] == ["run", "node", "plan"]
    run_id = events[0][2]["run_id"]
    assert events[-1][2]["subquestions"] == events[1][2]["subquestions"]

    bad = client.post(f"/research/{run_id}/plan/stream", json={"subquestions": []})
    assert bad.status_code == 422  # rejected before any event was sent

    rest = parse_sse(client.post(f"/research/{run_id}/plan/stream", json={"approve": True}).text)
    assert rest[0][0] == "run" and rest[-1][0] == "done"
    assert client.post(f"/research/{run_id}/plan/stream", json={"approve": True}).status_code == 409
    assert client.post("/research/" + "0" * 32 + "/plan/stream", json={"approve": True}).status_code == 404


def test_resume_continues_a_run_that_failed_part_way():
    settings = Settings()
    client = TestClient(create_app(settings, build_graph(FlakyWriterLLM(), OfflineSearch(), settings)))
    events = parse_sse(client.post("/research/stream", json={"question": "What is RAG?"}).text)
    assert events[-1][0] == "error"
    run_id = events[0][2]["run_id"]
    assert client.get(f"/research/{run_id}").json()["status"] == "interrupted"

    res = client.post(f"/research/{run_id}/resume")
    assert res.status_code == 200
    assert res.json()["status"] == "done"
    assert client.post(f"/research/{run_id}/resume").status_code == 409


# ------------------------------------------------------------------ run history
def test_history_lists_runs_newest_first(client):
    assert client.get("/research").json() == {"runs": [], "next_cursor": None}
    first = client.post("/research", json={"question": "What is RAG?"}).json()
    second = client.post("/research", json={"question": "What is LangGraph?", "review_plan": True}).json()

    page = client.get("/research", params={"limit": 1}).json()
    assert [(r["run_id"], r["status"]) for r in page["runs"]] == [(second["run_id"], "awaiting_plan")]
    rest = client.get("/research", params={"limit": 1, "cursor": page["next_cursor"]}).json()
    row = rest["runs"][0]
    assert (row["run_id"], row["status"], row["approved"]) == (first["run_id"], "done", True)
    assert row["question"] == "What is RAG?"
    assert row["created_at"].endswith("Z") or row["created_at"].endswith("+00:00")
    assert rest["next_cursor"] is None


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"cursor": "page-2"}, {"cursor": "x" * 65}])
def test_history_validates_paging(client, params):
    assert client.get("/research", params=params).status_code == 422


# ------------------------------------------------------------- delete and prune
def test_delete_run_over_http(client):
    run_id = client.post("/research", json={"question": "What is RAG?"}).json()["run_id"]
    res = client.delete(f"/research/{run_id}")
    assert res.status_code == 204 and res.content == b""
    assert client.get(f"/research/{run_id}").status_code == 404
    assert client.delete(f"/research/{run_id}").status_code == 404
    assert client.get("/research").json()["runs"] == []


def test_delete_refuses_a_run_in_progress(client):
    from research_agent.service import ACTIVE

    run_id = client.post("/research", json={"question": "What is RAG?", "review_plan": True}).json()["run_id"]
    with ACTIVE.hold(run_id):
        res = client.delete(f"/research/{run_id}")
    assert res.status_code == 409
    assert client.get(f"/research/{run_id}").status_code == 200


def test_startup_prunes_runs_past_retention(monkeypatch):
    from datetime import timedelta

    from research_agent import service

    settings = Settings(run_retention_days=7)
    graph = build_graph(OfflineLLM(), OfflineSearch(), settings)
    calls = []
    monkeypatch.setattr("research_agent.api.prune_runs", lambda g, age: calls.append((g, age)) or [])
    app = create_app(settings, graph)
    assert calls == []  # nothing happens until the server starts
    with TestClient(app):
        assert calls == [(graph, timedelta(days=7))]

    calls.clear()
    with TestClient(create_app(Settings(), graph)):
        assert calls == []  # no retention configured: runs are kept
    assert service.list_runs(graph).runs == []


def test_resume_over_sse():
    settings = Settings()
    client = TestClient(create_app(settings, build_graph(FlakyWriterLLM(), OfflineSearch(), settings)))
    run_id = parse_sse(client.post("/research/stream", json={"question": "What is RAG?"}).text)[0][2]["run_id"]

    events = parse_sse(client.post(f"/research/{run_id}/resume/stream").text)
    assert events[0] == ("run", 0, {"run_id": run_id})
    nodes = [d["node"] for e, _, d in events if e == "node"]
    assert "planner" not in nodes and "researcher" not in nodes  # finished steps aren't redone
    assert nodes[0] == "writer" and events[-1][0] == "done"

    assert client.post(f"/research/{run_id}/resume/stream").status_code == 409
    assert client.post("/research/" + "0" * 32 + "/resume/stream").status_code == 404


# ------------------------------------------------------------------ web UI
def test_serves_the_built_web_ui_next_to_the_api(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>Research agent</title>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    settings = Settings(web_dir=str(tmp_path))
    client = TestClient(create_app(settings, build_graph(OfflineLLM(), OfflineSearch(), settings)))

    page = client.get("/", params={"run": "abc"})
    assert page.status_code == 200 and "Research agent" in page.text
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/health").json()["status"] == "ok"  # API routes still win
    assert client.get("/research").json() == {"runs": [], "next_cursor": None}
    assert client.get("/nope.js").status_code == 404


def test_web_dir_must_hold_a_build(tmp_path):
    with pytest.raises(ValueError, match="npm run build"):
        create_app(Settings(web_dir=str(tmp_path)), build_graph(OfflineLLM(), OfflineSearch(), Settings()))


def test_no_web_ui_by_default(client):
    assert client.get("/").status_code == 404
