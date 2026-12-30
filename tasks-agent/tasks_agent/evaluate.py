"""Score the agent on ``evals/requests.jsonl`` against a freshly seeded fake board per case.

A case passes when the tool calls match (same names in the same order, and each expected
argument present with the expected value; extra arguments are allowed), the board ends in
the expected state, and the reply mentions what it should.

Deletes pause for confirmation. A case that expects one says ``"confirm": true`` (approve) or
``false`` (reject), and the runner resumes with that answer. A pause the case does not expect
is a problem, and the runner approves it anyway so the state checks see what the model would
have done; a case with ``confirm`` that never pauses is a problem too. Precision and recall are over
individual calls, so a run that does the right thing plus an extra write still loses points.

    python -m tasks_agent.evaluate                       # offline model, report only
    python -m tasks_agent.evaluate --min-pass-rate 0.95  # fail (exit 1) below the bar
    TASKS_AGENT_LLM=openai python -m tasks_agent.evaluate --json
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable

from langchain_core.language_models import BaseChatModel

from .agent import TasksAgent, build_model
from .client import TasksClient
from .fake_backend import FakeTasksBackend
from .tools import build_tools

EVAL_DIR = Path(__file__).resolve().parent.parent / "evals"


@dataclass
class CaseResult:
    id: str
    request: str
    passed: bool
    expected_calls: list[dict[str, Any]]
    actual_calls: list[dict[str, Any]]
    matched_calls: int
    problems: list[str] = field(default_factory=list)
    reply: str = ""
    paused: bool = False  # the run stopped for a confirmation


@dataclass
class Report:
    cases: list[CaseResult]

    @property
    def pass_rate(self) -> float:
        return sum(c.passed for c in self.cases) / len(self.cases) if self.cases else 0.0

    @property
    def precision(self) -> float:
        actual = sum(len(c.actual_calls) for c in self.cases)
        return sum(c.matched_calls for c in self.cases) / actual if actual else 1.0

    @property
    def recall(self) -> float:
        expected = sum(len(c.expected_calls) for c in self.cases)
        return sum(c.matched_calls for c in self.cases) / expected if expected else 1.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "cases": len(self.cases),
            "passed": sum(c.passed for c in self.cases),
            "pass_rate": round(self.pass_rate, 4),
            "call_precision": round(self.precision, 4),
            "call_recall": round(self.recall, 4),
            "results": [asdict(c) for c in self.cases],
        }


def load_board(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def load_cases(path: Path) -> list[dict[str, Any]]:
    cases = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    ids = [c["id"] for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case ids in " + str(path))
    return cases


def seed(board: dict[str, Any]) -> FakeTasksBackend:
    today = date.fromisoformat(board["today"])
    return FakeTasksBackend.seeded(board["tasks"], today=lambda: today)


def args_match(expected: dict[str, Any], actual: dict[str, Any], name: str = "") -> bool:
    """Every expected argument is present with the same value (enums and dates compared as text)."""
    def norm(value: Any) -> Any:
        return getattr(value, "value", value) if not isinstance(value, (date,)) else value.isoformat()

    # An omitted optional argument equals its default, which the eval writes as {} for list_tasks.
    defaults = {"overdue": False, "status": None} if name == "list_tasks" else {}
    for key, want in expected.items():
        have = actual.get(key, defaults.get(key, "__missing__"))
        if norm(have) != want and str(norm(have)).strip() != str(want).strip():
            return False
    for key, have in actual.items():
        # list_tasks with a filter the case did not ask for is a different question.
        if key in defaults and key not in expected and norm(have) not in (None, False):
            return False
    return True


def score_calls(expected: list[dict[str, Any]], actual: list[dict[str, Any]]) -> tuple[int, bool]:
    """Matched calls (in order, greedy) and whether the whole sequence is exact."""
    matched, cursor = 0, 0
    for call in actual:
        for index in range(cursor, len(expected)):
            if expected[index]["name"] == call["name"] and args_match(expected[index]["args"], call["args"], call["name"]):
                matched += 1
                cursor = index + 1
                break
    exact = matched == len(expected) == len(actual)
    return matched, exact


def check_state(case: dict[str, Any], before: dict[int, dict], after: dict[int, dict]) -> list[str]:
    problems: list[str] = []
    if case.get("unchanged") and before != after:
        problems.append("board changed but the case expects no writes")
    for raw_id, fields in case.get("state", {}).items():
        task = after.get(int(raw_id))
        if task is None:
            problems.append(f"task {raw_id} missing")
            continue
        for key, want in fields.items():
            if task.get(key) != want:
                problems.append(f"task {raw_id} {key}={task.get(key)!r}, expected {want!r}")
    for task_id in case.get("deleted", []):
        if task_id in after:
            problems.append(f"task {task_id} should have been deleted")
    expected_gone = set(case.get("deleted", []))
    for task_id in before:
        if task_id not in after and task_id not in expected_gone:
            problems.append(f"task {task_id} was deleted unexpectedly")
    if "created" in case:
        new = [t for i, t in after.items() if i not in before]
        if len(new) != 1:
            problems.append(f"expected one new task, found {len(new)}")
        else:
            for key, want in case["created"].items():
                if new[0].get(key) != want:
                    problems.append(f"new task {key}={new[0].get(key)!r}, expected {want!r}")
    elif len(after) > len(before) - len(expected_gone):
        problems.append("a task was created unexpectedly")
    return problems


def run_case(case: dict[str, Any], board: dict[str, Any], make_model: Callable[[Callable[[], date]], BaseChatModel]) -> CaseResult:
    backend = seed(board)
    before = backend.snapshot()
    with TasksClient("http://tasks.eval", transport=backend.transport()) as client:
        agent = TasksAgent(make_model(backend.today), build_tools(client), today=backend.today)
        result = agent.run(case["request"])
        paused = result.awaiting_confirmation
        problems: list[str] = []
        while result.awaiting_confirmation:
            if "confirm" not in case:
                problems.append("paused for confirmation but the case expects none")
            result = agent.resume(result.thread_id, approved=case.get("confirm", True))
    if "confirm" in case and not paused:
        problems.append("expected a confirmation step before the delete")
    actual = [{"name": c.name, "args": c.args} for c in result.tool_calls]
    matched, exact = score_calls(case["calls"], actual)
    if not exact:
        problems.insert(0, "tool calls differ")
    problems += check_state(case, before, backend.snapshot())
    for needle in case.get("reply_contains", []):
        if needle.lower() not in result.reply.lower():
            problems.append(f"reply lacks {needle!r}")
    if result.stopped:
        problems.append("hit the step limit")
    return CaseResult(
        case["id"], case["request"], not problems, case["calls"], actual, matched, problems, result.reply, paused
    )


def evaluate(
    cases_path: Path = EVAL_DIR / "requests.jsonl",
    board_path: Path = EVAL_DIR / "board.json",
    make_model: Callable[[Callable[[], date]], BaseChatModel] | None = None,
) -> Report:
    board = load_board(board_path)
    make_model = make_model or (lambda today: build_model(today=today))
    return Report([run_case(case, board, make_model) for case in load_cases(cases_path)])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", type=Path, default=EVAL_DIR / "requests.jsonl")
    parser.add_argument("--board", type=Path, default=EVAL_DIR / "board.json")
    parser.add_argument("--min-pass-rate", type=float, default=0.0)
    parser.add_argument("--min-precision", type=float, default=0.0)
    parser.add_argument("--min-recall", type=float, default=0.0)
    parser.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = parser.parse_args(argv)

    report = evaluate(args.cases, args.board)
    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
    else:
        for case in report.cases:
            mark = "PASS" if case.passed else "FAIL"
            print(f"{mark}  {case.id:<26} {case.request}")
            for problem in case.problems:
                print(f"      - {problem}")
            if not case.passed:
                print(f"      expected: {case.expected_calls}")
                print(f"      actual:   {case.actual_calls}")
        print(
            f"\n{sum(c.passed for c in report.cases)}/{len(report.cases)} cases passed "
            f"(pass rate {report.pass_rate:.2f}, call precision {report.precision:.2f}, "
            f"call recall {report.recall:.2f})"
        )
    failures = []
    if report.pass_rate < args.min_pass_rate:
        failures.append(f"pass rate {report.pass_rate:.2f} < {args.min_pass_rate}")
    if report.precision < args.min_precision:
        failures.append(f"precision {report.precision:.2f} < {args.min_precision}")
    if report.recall < args.min_recall:
        failures.append(f"recall {report.recall:.2f} < {args.min_recall}")
    for failure in failures:
        print("threshold not met: " + failure, file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
