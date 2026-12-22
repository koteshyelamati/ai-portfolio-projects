import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from research_agent.checkpoint import sqlite_checkpointer
from research_agent.cli import describe, main
from research_agent.config import Settings
from research_agent.graph import build_graph
from research_agent.search import OfflineSearch
from research_agent.state import Critique

from .fakes import FlakyWriterLLM, ScriptedLLM

ROOT = Path(__file__).resolve().parents[1]


def call(argv, graph=None, settings=None, stdin=""):
    out, err = io.StringIO(), io.StringIO()
    settings = settings or Settings()
    graph = graph or build_graph(ScriptedLLM(), OfflineSearch(), settings)
    code = main(argv, graph=graph, settings=settings, out=out, err=err, inp=io.StringIO(stdin))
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
    assert lines[0].startswith("run: ") and len(lines[0]) == len("run: ") + 32
    assert lines[1].startswith("plan: What is RAG?")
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


# ------------------------------------------------------------ plan review and resume
def test_review_plan_enter_approves():
    code, out, err = call(["What is RAG?", "--review-plan"], stdin="\n")
    assert code == 0
    assert "Proposed sub-questions:\n  1. What is RAG?" in err
    assert "## Sources" in out


def test_review_plan_edits_after_an_invalid_answer():
    search_log = []

    class LoggingSearch(OfflineSearch):
        def search(self, query, max_results):
            search_log.append(query)
            return super().search(query, max_results)

    settings = Settings()
    graph = build_graph(ScriptedLLM(), LoggingSearch(), settings)
    code, out, err = call(
        ["What is RAG?", "--review-plan", "--stream", "--json"], graph, settings,
        stdin=" | \nWhat is FastAPI? | what is fastapi? | What is AWS Lambda?\n",
    )
    assert code == 0, err
    assert "invalid plan: subquestions must contain at least one" in err
    assert "plan (edited): What is FastAPI? | What is AWS Lambda?" in err
    assert sorted(search_log) == ["What is AWS Lambda?", "What is FastAPI?"]
    assert json.loads(out)["subquestions"] == ["What is FastAPI?", "What is AWS Lambda?"]


def test_review_plan_without_an_answer_exits_1():
    code, out, err = call(["What is RAG?", "--review-plan"], stdin="")
    assert code == 1 and out == ""
    assert "stdin closed" in err and "--resume" not in err  # in-memory runs can't be resumed


def test_resume_an_interrupted_run_from_the_sqlite_file(tmp_path):
    db = tmp_path / "runs.db"
    settings = Settings(checkpoint_db=str(db))
    failing = build_graph(FlakyWriterLLM(), OfflineSearch(), settings, checkpointer=sqlite_checkpointer(db))
    code, _, err = call(["What is RAG?"], failing, settings)
    assert code == 1
    run_id = err.splitlines()[0].removeprefix("run: ")
    assert f"resume with: --resume {run_id}" in err

    fresh = build_graph(ScriptedLLM(), OfflineSearch(), settings, checkpointer=sqlite_checkpointer(db))
    code, out, err = call(["--resume", run_id, "--stream"], fresh, settings)
    assert code == 0, err
    assert "draft 1 written" in err and "plan:" not in err  # planning and research were not redone
    assert "## Sources" in out

    code, out2, _ = call(["--resume", run_id], fresh, settings)  # a finished run just prints again
    assert code == 0 and out2 == out


def test_resume_errors():
    code, _, err = call(["--resume", "nope"])
    assert code == 1 and "unknown run id: nope" in err
    code, _, err = main_without_graph(["--resume", "abc"])
    assert code == 2 and "--checkpoint-db" in err
    with pytest.raises(SystemExit):
        call(["What is RAG?", "--resume", "abc"])
    with pytest.raises(SystemExit):
        call([])


def main_without_graph(argv):
    out, err = io.StringIO(), io.StringIO()
    return main(argv, settings=Settings(), out=out, err=err), out.getvalue(), err.getvalue()
