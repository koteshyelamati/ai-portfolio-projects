import io
import re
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


# ---------------------------------------------------------------- live mode

from research_agent.evaluate import (  # noqa: E402
    EXIT_INCONCLUSIVE,
    LIVE_CASES,
    LIVE_MIN_PRECISION,
    LIVE_MIN_RECALL,
    select_cases,
)
from research_agent.service import SearchFailure  # noqa: E402

WIKI_ARTICLE = re.compile(r"https://en\.wikipedia\.org/wiki/[A-Za-z0-9_()%.,'-]+")


def test_live_cases_are_wikipedia_articles():
    cases = load_cases(LIVE_CASES)
    assert len(cases) >= 5
    for case in cases:
        urls = case.expected_urls + case.acceptable_urls
        for url in urls:
            assert WIKI_ARTICLE.fullmatch(url), (case.id, url)
            assert " " not in url and "#" not in url
        assert not set(case.expected_urls) & set(case.acceptable_urls), case.id


def fake_run(results):
    calls = []

    def _run(graph, question, settings):
        calls.append((question, settings))
        outcome = results[question]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return _run, calls


def live_result(*cited, failures=()):
    r = result(*cited)
    r.search_failures = [SearchFailure(query=q, error="HTTP 429") for q in failures]
    return r


CASES = [
    Case("a", "qa", expected_urls=("https://a",)),
    Case("b", "qb", expected_urls=("https://b",)),
    Case("c", "qc", expected_urls=("https://c",)),
]


def test_incomplete_cases_are_left_out_of_the_means(monkeypatch):
    run_fn, _ = fake_run({
        "qa": live_result("https://a"),
        "qb": live_result(failures=["qb"]),  # rate-limited: nothing cited
        "qc": live_result("https://c", "https://x", failures=["qc history"]),
    })
    monkeypatch.setattr("research_agent.evaluate.run", run_fn)
    report = evaluate(None, CASES, Settings(), skip_incomplete=True)
    assert [s.incomplete for s in report.cases] == [False, True, True]
    assert (report.scored, report.incomplete) == (1, 2)
    assert (report.precision, report.recall) == (1.0, 1.0)  # only case a counts
    assert report.passed and not report.inconclusive
    text = format_report(report)
    assert "search failed: qb: HTTP 429" in text
    assert text.count("incomplete: searches failed, not counted") == 2
    assert text.splitlines()[-1] == "scored 1 of 3; 2 incomplete"


def test_offline_mode_still_counts_cases_with_failed_searches(monkeypatch):
    run_fn, _ = fake_run({"qa": live_result("https://a"), "qb": live_result(failures=["qb"]), "qc": live_result("https://c")})
    monkeypatch.setattr("research_agent.evaluate.run", run_fn)
    report = evaluate(None, CASES, Settings())
    assert report.scored == 3 and report.incomplete == 0
    assert report.recall == pytest.approx(2 / 3)
    assert "search failed: qb: HTTP 429" in format_report(report)


def test_everything_incomplete_is_inconclusive(monkeypatch):
    run_fn, _ = fake_run({q: live_result(failures=[q]) for q in ("qa", "qb", "qc")})
    monkeypatch.setattr("research_agent.evaluate.run", run_fn)
    report = evaluate(None, CASES, Settings(), skip_incomplete=True)
    assert report.inconclusive and not report.passed
    assert (report.precision, report.recall, report.scored) == (0.0, 0.0, 0)
    lines = format_report(report).splitlines()
    assert lines[-1].startswith("INCONCLUSIVE")
    assert not any(line.startswith("mean") for line in lines)


def test_errors_still_fail_live_runs(monkeypatch):
    run_fn, _ = fake_run({"qa": live_result("https://a"), "qb": RuntimeError("boom"), "qc": live_result("https://c")})
    monkeypatch.setattr("research_agent.evaluate.run", run_fn)
    report = evaluate(None, CASES, Settings(), skip_incomplete=True)
    assert not report.passed and report.cases[1].error == "RuntimeError: boom"


def test_pause_between_questions_only():
    pauses = []
    graph, settings = offline_graph()
    cases = load_cases(DEFAULT_CASES)[:3]
    evaluate(graph, cases, settings, pause=2.5, sleep=pauses.append)
    assert pauses == [2.5, 2.5]


def test_select_cases():
    assert [c.id for c in select_cases(CASES, ["c", "a"])] == ["a", "c"]  # file order
    assert select_cases(CASES, []) == CASES
    with pytest.raises(ValueError, match="unknown case id"):
        select_cases(CASES, ["a", "zzz"])


def test_live_cli_uses_wikipedia_live_cases_and_live_thresholds(monkeypatch):
    live = load_cases(LIVE_CASES)
    results = {c.question: live_result(*c.expected_urls) for c in live}
    results[live[1].question] = live_result(failures=["x"])
    run_fn, calls = fake_run(results)
    monkeypatch.setattr("research_agent.evaluate.run", run_fn)
    pauses, out = [], io.StringIO()
    code = main(["--live", "--json"], graph=object(), settings=Settings(), out=out, sleep=pauses.append)
    body = json.loads(out.getvalue())
    assert code == 0
    assert [q for q, _ in calls] == [c.question for c in live]
    assert all(s.search_provider == "wikipedia" and s.fetch_pages for _, s in calls)
    assert body["thresholds"] == {"precision": LIVE_MIN_PRECISION, "recall": LIVE_MIN_RECALL}
    assert body["incomplete"] == 1 and body["scored"] == len(live) - 1
    assert len(pauses) == len(live) - 1 and all(p > 0 for p in pauses)


def test_live_cli_case_filter_overrides_and_exit_codes(monkeypatch):
    live = load_cases(LIVE_CASES)
    first = live[0]
    run_fn, calls = fake_run({first.question: live_result(failures=["x"])})
    monkeypatch.setattr("research_agent.evaluate.run", run_fn)
    out = io.StringIO()
    argv = ["--live", "--case", first.id, "--pause", "0", "--min-recall", "0.9"]
    assert main(argv, graph=object(), settings=Settings(), out=out, sleep=pytest.fail) == EXIT_INCONCLUSIVE
    assert len(calls) == 1
    assert "INCONCLUSIVE" in out.getvalue()
    assert main(["--live", "--case", "nope"], graph=object(), settings=Settings()) == 2
    with pytest.raises(SystemExit):
        main(["--pause", "-1"], graph=object(), settings=Settings())
