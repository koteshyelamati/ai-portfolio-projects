import json

import pytest
from fastapi.testclient import TestClient

from research_agent.api import create_app, format_sse
from research_agent.config import Settings
from research_agent.graph import build_graph
from research_agent.llm import OfflineLLM
from research_agent.search import OfflineSearch

from .fakes import ScriptedLLM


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
    body = res.json()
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
        yield ("updates", {"planner": {"subquestions": ["a"]}})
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
    assert [e for e, _, _ in events] == ["node", "error"]
    assert "secret" not in json.dumps(events)


def test_format_sse_keeps_multiline_text_on_one_data_line():
    text = format_sse("node", {"draft": "a\n\nb"}, 3)
    assert text == 'event: node\nid: 3\ndata: {"draft": "a\\n\\nb"}\n\n'
