import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from research_agent.cli import describe, main
from research_agent.config import Settings
from research_agent.graph import build_graph
from research_agent.search import OfflineSearch
from research_agent.state import Critique

from .fakes import ScriptedLLM

ROOT = Path(__file__).resolve().parents[1]


def call(argv, graph=None, settings=None):
    out, err = io.StringIO(), io.StringIO()
    settings = settings or Settings()
    graph = graph or build_graph(ScriptedLLM(), OfflineSearch(), settings)
    code = main(argv, graph=graph, settings=settings, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def test_prints_the_report():
    code, out, err = call(["What is RAG?"])
    assert code == 0
    assert "## Sources" in out
    assert err == ""


def test_json_output():
    code, out, _ = call(["What is RAG?", "--json"])
    body = json.loads(out)
    assert code == 0 and body["approved"] is True and body["sources"]


def test_stream_prints_progress_to_stderr_and_report_to_stdout():
    settings = Settings()
    llm = ScriptedLLM(reviews=[Critique(approved=False, feedback="more detail"), Critique(approved=True)])
    code, out, err = call(["What is RAG?", "--stream"], build_graph(llm, OfflineSearch(), settings), settings)
    lines = err.splitlines()
    assert code == 0
    assert lines[0].startswith("plan: What is RAG?")
    assert sum(line.startswith("research [") for line in lines) == 3
    assert "review: changes requested — more detail" in lines
    assert lines[-1] == "review: approved"
    assert out.startswith("**What is RAG?**")


def test_max_revisions_flag_is_validated():
    code, _, err = call(["What is RAG?", "--max-revisions", "9"])
    assert code == 2 and "max_revisions" in err


def test_short_question_is_rejected():
    with pytest.raises(SystemExit) as exc:
        call(["  a "])
    assert exc.value.code == 2


def test_failures_exit_1_without_a_traceback():
    class Boom:
        def invoke(self, *a, **k):
            raise RuntimeError("search backend down")

    code, out, err = call(["What is RAG?"], graph=Boom())
    assert code == 1 and out == ""
    assert err.strip() == "research failed: RuntimeError: search backend down"


def test_describe_search_failures():
    event = {"node": "researcher", "query": "q", "query_index": 0, "sources": [], "summary": "Search failed: HTTP 429"}
    assert describe(event) == "research [0] 'q': Search failed: HTTP 429"


def test_describe_follow_up_searches():
    text = describe({"node": "critic", "approved": False, "feedback": "gap", "follow_up_queries": ["x"]})
    assert text == "review: changes requested — gap; searching ['x']"


def test_module_entry_point_runs_offline():
    env = {"PATH": "", "RESEARCH_LLM": "offline", "RESEARCH_SEARCH": "offline"}
    proc = subprocess.run(
        [sys.executable, "-m", "research_agent", "What is LangGraph?", "--json"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["question"] == "What is LangGraph?"
