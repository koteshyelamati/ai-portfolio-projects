"""Score the agent's citations against a small labelled question set.

    python -m research_agent.evaluate [--cases evals/questions.json] [--json]
    python -m research_agent.evaluate --live [--case ID ...] [--pause 5]

For each question, *precision* is the share of cited sources that are expected
or acceptable, and *recall* the share of expected sources that were cited.
Overall scores are macro averages, so every question counts the same. The run
fails (exit 1) when an average drops below its threshold, which makes it usable
as a regression check in CI. It uses the same settings as the agent, so the
offline defaults are deterministic and a real model/search can be scored too.

``--live`` scores ``evals/live_questions.json`` (labelled with Wikipedia article
URLs) against live Wikipedia search with page fetching. Free search APIs often
rate-limit, so a question whose searches failed is reported as *incomplete* and
left out of the means rather than failing the run; when nothing could be scored
the run is inconclusive (exit 3).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Callable, Sequence, TextIO

from .config import Settings
from .graph import build_default_graph
from .service import ResearchResult, run
from .state import normalize_url

EVALS_DIR = Path(__file__).resolve().parents[1] / "evals"
DEFAULT_CASES = EVALS_DIR / "questions.json"
LIVE_CASES = EVALS_DIR / "live_questions.json"
DEFAULT_MIN_PRECISION = 0.8
DEFAULT_MIN_RECALL = 0.8
# Live answers cite whatever Wikipedia ranks highly, so related articles that
# aren't labelled are common; recall on the labelled article matters more.
LIVE_MIN_PRECISION = 0.5
LIVE_MIN_RECALL = 0.7
DEFAULT_LIVE_PAUSE = 5.0  # seconds between live questions, to stay under rate limits
EXIT_INCONCLUSIVE = 3


@dataclass(frozen=True)
class Case:
    id: str
    question: str
    expected_urls: tuple[str, ...]
    acceptable_urls: tuple[str, ...] = ()


@dataclass
class CaseScore:
    id: str
    question: str
    precision: float
    recall: float
    approved: bool
    revisions: int
    missing: list[str] = field(default_factory=list)  # expected but not cited
    unexpected: list[str] = field(default_factory=list)  # cited but neither expected nor acceptable
    error: str = ""
    search_failures: list[str] = field(default_factory=list)  # "query: reason" for failed searches
    incomplete: bool = False  # searches failed and the score was left out of the means


@dataclass
class Report:
    cases: list[CaseScore]
    precision: float
    recall: float
    approval_rate: float
    mean_revisions: float
    passed: bool
    thresholds: dict[str, float]
    scored: int = 0  # cases that count towards the means
    incomplete: int = 0  # cases left out because their searches failed
    inconclusive: bool = False  # nothing could be scored


def load_cases(path: Path) -> list[Case]:
    data = json.loads(Path(path).read_text("utf-8"))
    raw = data["cases"] if isinstance(data, dict) else data
    cases, seen = [], set()
    for item in raw:
        case = Case(
            id=item["id"],
            question=item["question"],
            expected_urls=tuple(item["expected_urls"]),
            acceptable_urls=tuple(item.get("acceptable_urls", ())),
        )
        if not case.expected_urls:
            raise ValueError(f"case {case.id!r} has no expected_urls")
        if case.id in seen:
            raise ValueError(f"duplicate case id {case.id!r}")
        seen.add(case.id)
        cases.append(case)
    if not cases:
        raise ValueError(f"no cases in {path}")
    return cases


def score(case: Case, result: ResearchResult) -> CaseScore:
    expected = {normalize_url(u): u for u in case.expected_urls}
    allowed = set(expected) | {normalize_url(u) for u in case.acceptable_urls}
    cited = {normalize_url(s.url): s.url for s in result.sources if s.cited}
    hits = expected.keys() & cited.keys()
    return CaseScore(
        id=case.id,
        question=case.question,
        # Citing nothing is a failure, not a vacuous 100%.
        precision=len(cited.keys() & allowed) / len(cited) if cited else 0.0,
        recall=len(hits) / len(expected),
        approved=result.approved,
        revisions=result.revisions,
        missing=sorted(expected[k] for k in expected.keys() - hits),
        unexpected=sorted(cited[k] for k in cited.keys() - allowed),
        search_failures=[f"{f.query}: {f.error}" for f in result.search_failures],
    )


def evaluate(
    graph,
    cases: Sequence[Case],
    settings: Settings,
    min_precision: float = DEFAULT_MIN_PRECISION,
    min_recall: float = DEFAULT_MIN_RECALL,
    skip_incomplete: bool = False,
    pause: float = 0.0,
    sleep: Callable[[float], None] = time.sleep,
) -> Report:
    """Score every case. With ``skip_incomplete``, cases whose searches failed
    are reported but left out of the means (live search is often rate-limited)."""
    scores = []
    for i, case in enumerate(cases):
        if i and pause > 0:
            sleep(pause)
        try:
            case_score = score(case, run(graph, case.question, settings))
            case_score.incomplete = skip_incomplete and bool(case_score.search_failures)
            scores.append(case_score)
        except Exception as exc:  # one broken question shouldn't hide the others' scores
            scores.append(
                CaseScore(
                    id=case.id, question=case.question, precision=0.0, recall=0.0, approved=False,
                    revisions=0, missing=list(case.expected_urls), error=f"{exc.__class__.__name__}: {exc}",
                )
            )
    counted = [s for s in scores if not s.incomplete]
    n = len(counted)

    def mean(values) -> float:
        return sum(values) / n if n else 0.0

    precision = mean(s.precision for s in counted)
    recall = mean(s.recall for s in counted)
    return Report(
        cases=scores,
        precision=precision,
        recall=recall,
        approval_rate=mean(s.approved for s in counted),
        mean_revisions=mean(s.revisions for s in counted),
        passed=n > 0 and precision >= min_precision and recall >= min_recall and not any(s.error for s in scores),
        thresholds={"precision": min_precision, "recall": min_recall},
        scored=n,
        incomplete=len(scores) - n,
        inconclusive=n == 0,
    )


def format_report(report: Report) -> str:
    width = max(len(s.id) for s in report.cases)
    lines = [f"{'case':<{width}}  precision  recall  approved  revisions"]
    for s in report.cases:
        lines.append(
            f"{s.id:<{width}}  {s.precision:>9.2f}  {s.recall:>6.2f}  {'yes' if s.approved else 'no':>8}  {s.revisions:>9}"
        )
        if s.incomplete:
            lines.append(f"{'':<{width}}  incomplete: searches failed, not counted")
        for failure in s.search_failures:
            lines.append(f"{'':<{width}}  search failed: {failure}")
        if s.error:
            lines.append(f"{'':<{width}}  error: {s.error}")
        for url in s.missing:
            lines.append(f"{'':<{width}}  missing: {url}")
        for url in s.unexpected:
            lines.append(f"{'':<{width}}  unexpected: {url}")
    if report.inconclusive:  # a row of zeros would read as a real (terrible) score
        lines.append("INCONCLUSIVE (no case could be scored: every one had failed searches or no cases ran)")
        return "\n".join(lines)
    lines.append(
        f"{'mean':<{width}}  {report.precision:>9.2f}  {report.recall:>6.2f}  "
        f"{report.approval_rate:>7.0%}  {report.mean_revisions:>9.2f}"
    )
    t = report.thresholds
    verdict = "PASS" if report.passed else "FAIL"
    lines.append(f"{verdict} (needs precision >= {t['precision']:.2f}, recall >= {t['recall']:.2f}, no errors)")
    if report.incomplete:
        lines.append(f"scored {report.scored} of {report.scored + report.incomplete}; {report.incomplete} incomplete")
    return "\n".join(lines)


def _fraction(text: str) -> float:
    value = float(text)
    if not 0.0 <= value <= 1.0:
        raise argparse.ArgumentTypeError("must be between 0 and 1")
    return value


def _seconds(text: str) -> float:
    value = float(text)
    if not 0.0 <= value <= 600.0:
        raise argparse.ArgumentTypeError("must be between 0 and 600 seconds")
    return value


def select_cases(cases: Sequence[Case], ids: Sequence[str]) -> list[Case]:
    """The cases named in ``ids`` (in file order), or all of them when none are named."""
    if not ids:
        return list(cases)
    unknown = sorted(set(ids) - {c.id for c in cases})
    if unknown:
        raise ValueError(f"unknown case id(s): {', '.join(unknown)}")
    return [c for c in cases if c.id in set(ids)]


def main(
    argv: Sequence[str] | None = None,
    graph=None,
    settings: Settings | None = None,
    out: TextIO | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    out = out or sys.stdout
    parser = argparse.ArgumentParser(prog="research_agent.evaluate", description=__doc__.split("\n\n")[0])
    parser.add_argument("--cases", type=Path, help="JSON file of labelled questions")
    parser.add_argument(
        "--live", action="store_true",
        help="score evals/live_questions.json with Wikipedia search and page fetching; "
        "questions whose searches failed are reported as incomplete",
    )
    parser.add_argument("--case", action="append", default=[], metavar="ID", help="only run this case (repeatable)")
    parser.add_argument("--pause", type=_seconds, help=f"seconds between questions (live default {DEFAULT_LIVE_PAUSE:g})")
    parser.add_argument("--min-precision", type=_fraction)
    parser.add_argument("--min-recall", type=_fraction)
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    try:
        cases = load_cases(args.cases or (LIVE_CASES if args.live else DEFAULT_CASES))
        cases = select_cases(cases, args.case)
    except (OSError, ValueError, KeyError) as exc:
        print(f"could not load cases: {exc}", file=sys.stderr)
        return 2
    settings = settings or Settings.from_env()
    if args.live:
        # Keep the configured LLM but always score live Wikipedia pages.
        settings = replace(settings, search_provider="wikipedia", fetch_pages=True)
    graph = graph if graph is not None else build_default_graph(settings)
    min_precision = args.min_precision if args.min_precision is not None else (
        LIVE_MIN_PRECISION if args.live else DEFAULT_MIN_PRECISION
    )
    min_recall = args.min_recall if args.min_recall is not None else (LIVE_MIN_RECALL if args.live else DEFAULT_MIN_RECALL)
    pause = args.pause if args.pause is not None else (DEFAULT_LIVE_PAUSE if args.live else 0.0)
    report = evaluate(
        graph, cases, settings, min_precision, min_recall, skip_incomplete=args.live, pause=pause, sleep=sleep
    )
    print(json.dumps(asdict(report), indent=2) if args.json else format_report(report), file=out)
    if report.inconclusive:
        return EXIT_INCONCLUSIVE
    return 0 if report.passed else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
