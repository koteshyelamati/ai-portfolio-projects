import io
import json

import pytest

from research_agent.config import Settings
from research_agent.evaluate import DEFAULT_CASES, Case, evaluate, format_report, load_cases, main, score
from research_agent.graph import build_graph
from research_agent.llm import OfflineLLM
from research_agent.search import OfflineSearch
from research_agent.service import ResearchResult, SourceOut


def result(*cited, uncited=()):
    sources = [SourceOut(n=i, url=u, title=u, cited=True) for i, u in enumerate(cited, start=1)]
    sources += [SourceOut(n=len(sources) + i, url=u, title=u, cited=False) for i, u in enumerate(uncited, start=1)]
    return ResearchResult(question="q", report="", answer="", subquestions=[], sources=sources, approved=True, revisions=1)


CASE = Case("c", "q", expected_urls=("https://a", "https://b"), acceptable_urls=("https://ok",))


def test_score_precision_recall_and_reasons():
    s = score(CASE, result("https://a", "https://ok", "https://x", uncited=["https://b"]))
    assert s.precision == pytest.approx(2 / 3)  # a and the acceptable extra count
    assert s.recall == 0.5  # b was found but not cited
    assert s.missing == ["https://b"]
    assert s.unexpected == ["https://x"]


def test_score_normalises_urls_and_treats_no_citations_as_zero():
    assert score(CASE, result("http://www.A/", "https://b#top")).recall == 1.0
    empty = score(CASE, result(uncited=["https://a"]))
    assert (empty.precision, empty.recall) == (0.0, 0.0)


def test_load_cases_validates(tmp_path):
    path = tmp_path / "cases.json"
    path.write_text(json.dumps([{"id": "a", "question": "q", "expected_urls": []}]))
    with pytest.raises(ValueError, match="no expected_urls"):
        load_cases(path)
    path.write_text(json.dumps({"cases": [{"id": "a", "question": "q", "expected_urls": ["u"]}] * 2}))
    with pytest.raises(ValueError, match="duplicate"):
        load_cases(path)
    path.write_text(json.dumps({"cases": []}))
    with pytest.raises(ValueError, match="no cases"):
        load_cases(path)


def test_bundled_cases_point_at_the_offline_corpus():
    urls = {d.url for d in OfflineSearch().documents}
    cases = load_cases(DEFAULT_CASES)
    assert len(cases) >= 8
    for case in cases:
        assert set(case.expected_urls) | set(case.acceptable_urls) <= urls, case.id


def offline_graph():
    settings = Settings()
    return build_graph(OfflineLLM(), OfflineSearch(), settings), settings


def test_offline_agent_meets_the_bundled_thresholds():
    graph, settings = offline_graph()
    report = evaluate(graph, load_cases(DEFAULT_CASES), settings)
    assert report.passed, format_report(report)
    assert report.approval_rate == 1.0


def test_errors_are_reported_per_case_and_fail_the_run():
    class Broken:
        def invoke(self, *a, **k):
            raise RuntimeError("model down")

    report = evaluate(Broken(), [CASE], Settings(), min_precision=0, min_recall=0)
    assert report.passed is False
    assert report.cases[0].error == "RuntimeError: model down"
    assert "error: RuntimeError: model down" in format_report(report)


def test_cli_exit_codes_and_json(tmp_path):
    graph, settings = offline_graph()
    out = io.StringIO()
    assert main(["--json"], graph=graph, settings=settings, out=out) == 0
    body = json.loads(out.getvalue())
    assert body["passed"] is True and len(body["cases"]) == len(load_cases(DEFAULT_CASES))

    unreachable = tmp_path / "hard.json"
    unreachable.write_text(json.dumps([{"id": "x", "question": "What is RAG?", "expected_urls": ["https://nowhere"]}]))
    out = io.StringIO()
    assert main(["--cases", str(unreachable)], graph=graph, settings=settings, out=out) == 1
    assert "missing: https://nowhere" in out.getvalue()
    assert out.getvalue().splitlines()[-1].startswith("FAIL")
    assert main(["--cases", str(tmp_path / "missing.json")], graph=graph, settings=settings) == 2
    with pytest.raises(SystemExit):
        main(["--min-precision", "1.5"], graph=graph, settings=settings)
