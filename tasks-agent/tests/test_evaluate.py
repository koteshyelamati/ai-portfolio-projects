import json

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from tasks_agent.evaluate import EVAL_DIR, args_match, evaluate, load_cases, main, score_calls


def test_eval_set_is_well_formed():
    cases = load_cases(EVAL_DIR / "requests.jsonl")
    assert len(cases) >= 20
    tools = {"list_tasks", "get_task", "create_task", "update_task", "move_task", "delete_task"}
    for case in cases:
        assert case["request"].strip()
        assert all(call["name"] in tools for call in case["calls"])
        # Every case that deletes says whether the user approves.
        if any(call["name"] == "delete_task" for call in case["calls"]):
            assert isinstance(case.get("confirm"), bool), case["id"]


def test_offline_model_passes_every_case():
    report = evaluate()
    failing = {c.id: c.problems for c in report.cases if not c.passed}
    assert failing == {}
    assert report.precision == report.recall == 1.0


def test_args_match_allows_extra_args_but_not_unasked_filters():
    assert args_match({"task_id": 1}, {"task_id": 1, "status": "DONE"})
    assert args_match({}, {"overdue": False}, "list_tasks")
    assert not args_match({}, {"overdue": True}, "list_tasks")
    assert not args_match({}, {"status": "DONE"}, "list_tasks")
    assert not args_match({"task_id": 1}, {"task_id": 2})
    assert args_match({"title": "Book venue"}, {"title": " Book venue "})


def test_score_calls_counts_in_order():
    expected = [{"name": "list_tasks", "args": {}}, {"name": "move_task", "args": {"task_id": 1}}]
    assert score_calls(expected, [{"name": "list_tasks", "args": {}}, {"name": "move_task", "args": {"task_id": 1}}]) == (2, True)
    # An extra write lowers precision and breaks exactness.
    assert score_calls(expected, [
        {"name": "list_tasks", "args": {}},
        {"name": "move_task", "args": {"task_id": 1}},
        {"name": "delete_task", "args": {"task_id": 1}},
    ]) == (2, False)
    assert score_calls(expected, [{"name": "move_task", "args": {"task_id": 1}}]) == (1, False)


class DeleteEverythingModel(BaseChatModel):
    """A careless model: deletes task 1 whatever it is asked, then says it is done."""

    @property
    def _llm_type(self) -> str:
        return "careless"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if isinstance(messages[-1], ToolMessage):
            message = AIMessage("Done.")
        else:
            message = AIMessage("", tool_calls=[{"name": "delete_task", "args": {"task_id": 1}, "id": "d1",
                                                 "type": "tool_call"}])
        return ChatResult(generations=[ChatGeneration(message=message)])


def test_a_bad_model_scores_badly_and_state_checks_catch_it(tmp_path):
    cases = tmp_path / "cases.jsonl"
    cases.write_text("\n".join(json.dumps(c) for c in [
        {"id": "close", "request": "close task 1", "calls": [{"name": "move_task", "args": {"task_id": 1, "status": "DONE"}}],
         "state": {"1": {"status": "DONE"}}},
        {"id": "list", "request": "show tasks", "calls": [{"name": "list_tasks", "args": {}}], "unchanged": True},
    ]))
    report = evaluate(cases, EVAL_DIR / "board.json", make_model=lambda today: DeleteEverythingModel())
    assert report.pass_rate == 0.0 and report.precision == 0.0 and report.recall == 0.0
    close, listing = report.cases
    assert "task 1 missing" in close.problems
    assert "board changed but the case expects no writes" in listing.problems
    assert "task 1 was deleted unexpectedly" in listing.problems
    # The delete paused, and the cases did not expect it; the runner approved to see the damage.
    assert all(c.paused and "paused for confirmation but the case expects none" in c.problems for c in report.cases)


class NoDeleteModel(BaseChatModel):
    """Answers without calling any tool."""

    @property
    def _llm_type(self) -> str:
        return "no-delete"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=AIMessage("Deleted it."))])


def test_a_case_expecting_confirmation_fails_when_none_happens(tmp_path):
    cases = tmp_path / "cases.jsonl"
    cases.write_text(json.dumps({"id": "del", "request": "delete task 4", "confirm": True,
                                 "calls": [{"name": "delete_task", "args": {"task_id": 4}}], "deleted": [4]}))
    (case,) = evaluate(cases, EVAL_DIR / "board.json", make_model=lambda today: NoDeleteModel()).cases
    assert not case.passed and not case.paused
    assert "expected a confirmation step before the delete" in case.problems


def test_rejected_delete_case_scores_the_rejected_call():
    (case,) = [c for c in evaluate().cases if c.id == "delete-rejected"]
    assert case.passed and case.paused
    assert case.actual_calls == [{"name": "delete_task", "args": {"task_id": 4}}]


def test_cli_thresholds(capsys):
    assert main(["--min-pass-rate", "1.0", "--min-precision", "1.0", "--min-recall", "1.0"]) == 0
    assert "26/26 cases passed" in capsys.readouterr().out
    assert main(["--json"]) == 0
    assert json.loads(capsys.readouterr().out)["pass_rate"] == 1.0
