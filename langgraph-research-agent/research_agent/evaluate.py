"""Score the agent's citations against a small labelled question set.

    python -m research_agent.evaluate [--cases evals/questions.json] [--json]

For each question, *precision* is the share of cited sources that are expected
or acceptable, and *recall* the share of expected sources that were cited.
Overall scores are macro averages, so every question counts the same. The run
fails (exit 1) when an average drops below its threshold, which makes it usable
as a regression check in CI. It uses the same settings as the agent, so the
offline defaults are deterministic and a real model/search can be scored too.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Sequence, TextIO

from .config import Settings
from .graph import build_default_graph
from .service import ResearchResult, run
from .state import normalize_url

DEFAULT_CASES = Path(__file__).resolve().parents[1] / "evals" / "questions.json"
DEFAULT_MIN_PRECISION = 0.8
DEFAULT_MIN_RECALL = 0.8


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


@dataclass
class Report:
    cases: list[CaseScore]
    precision: float
    recall: float
    approval_rate: float
    mean_revisions: float
    passed: bool
    thresholds: dict[str, float]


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
    )


def evaluate(
    graph,
    cases: Sequence[Case],
    settings: Settings,
    min_precision: float = DEFAULT_MIN_PRECISION,
    min_recall: float = DEFAULT_MIN_RECALL,
) -> Report:
    scores = []
    for case in cases:
        try:
            scores.append(score(case, run(graph, case.question, settings)))
        except Exception as exc:  # one broken question shouldn't hide the others' scores
            scores.append(
                CaseScore(
                    id=case.id, question=case.question, precision=0.0, recall=0.0, approved=False,
                    revisions=0, missing=list(case.expected_urls), error=f"{exc.__class__.__name__}: {exc}",
                )
            )
    n = len(scores)
    precision = sum(s.precision for s in scores) / n
    recall = sum(s.recall for s in scores) / n
    return Report(
        cases=scores,
        precision=precision,
        recall=recall,
        approval_rate=sum(s.approved for s in scores) / n,
        mean_revisions=sum(s.revisions for s in scores) / n,
        passed=precision >= min_precision and recall >= min_recall and not any(s.error for s in scores),
        thresholds={"precision": min_precision, "recall": min_recall},
    )


def format_report(report: Report) -> str:
    width = max(len(s.id) for s in report.cases)
    lines = [f"{'case':<{width}}  precision  recall  approved  revisions"]
    for s in report.cases:
        lines.append(
            f"{s.id:<{width}}  {s.precision:>9.2f}  {s.recall:>6.2f}  {'yes' if s.approved else 'no':>8}  {s.revisions:>9}"
        )
        if s.error:
            lines.append(f"{'':<{width}}  error: {s.error}")
        for url in s.missing:
            lines.append(f"{'':<{width}}  missing: {url}")
        for url in s.unexpected:
            lines.append(f"{'':<{width}}  unexpected: {url}")
    lines.append(
        f"{'mean':<{width}}  {report.precision:>9.2f}  {report.recall:>6.2f}  "
        f"{report.approval_rate:>7.0%}  {report.mean_revisions:>9.2f}"
    )
    t = report.thresholds
    verdict = "PASS" if report.passed else "FAIL"
    lines.append(f"{verdict} (needs precision >= {t['precision']:.2f}, recall >= {t['recall']:.2f}, no errors)")
    return "\n".join(lines)


def _fraction(text: str) -> float:
    value = float(text)
    if not 0.0 <= value <= 1.0:
        raise argparse.ArgumentTypeError("must be between 0 and 1")
    return value


def main(
    argv: Sequence[str] | None = None, graph=None, settings: Settings | None = None, out: TextIO | None = None
) -> int:
    out = out or sys.stdout
    parser = argparse.ArgumentParser(prog="research_agent.evaluate", description=__doc__.split("\n\n")[0])
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES, help="JSON file of labelled questions")
    parser.add_argument("--min-precision", type=_fraction, default=DEFAULT_MIN_PRECISION)
    parser.add_argument("--min-recall", type=_fraction, default=DEFAULT_MIN_RECALL)
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    try:
        cases = load_cases(args.cases)
    except (OSError, ValueError, KeyError) as exc:
        print(f"could not load cases: {exc}", file=sys.stderr)
        return 2
    settings = settings or Settings.from_env()
    graph = graph if graph is not None else build_default_graph(settings)
    report = evaluate(graph, cases, settings, args.min_precision, args.min_recall)
    print(json.dumps(asdict(report), indent=2) if args.json else format_report(report), file=out)
    return 0 if report.passed else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
