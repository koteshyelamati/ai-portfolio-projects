from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from tasks_agent.agent import TasksAgent, build_model
from tasks_agent.offline_model import OfflineChatModel
from tasks_agent.tools import build_tools

from .conftest import TODAY


@pytest.fixture
def agent(client):
    return TasksAgent(OfflineChatModel(today=lambda: TODAY), build_tools(client), today=lambda: TODAY)


def test_single_tool_round(agent, backend):
    result = agent.run("close task 1")
    assert [(c.name, c.args) for c in result.tool_calls] == [("move_task", {"task_id": 1, "status": "DONE"})]
    assert result.tool_calls[0].result["moved"]["status"] == "DONE"
    assert result.reply == "Closed #1 Fix login bug."
    assert result.model_turns == 2 and not result.stopped
    assert backend.snapshot()[1]["status"] == "DONE"


def test_title_lookup_takes_two_rounds(agent, backend):
    result = agent.run("start the release notes")
    assert [c.name for c in result.tool_calls] == ["list_tasks", "move_task"]
    assert result.tool_calls[1].args == {"task_id": 2, "status": "IN_PROGRESS"}
    assert result.model_turns == 3


def test_ambiguous_title_asks_instead_of_acting(agent, backend):
    backend.add("Fix signup bug")
    result = agent.run("close the bug")
    assert [c.name for c in result.tool_calls] == ["list_tasks"]
    assert "matches several tasks" in result.reply and "#1" in result.reply and "#5" in result.reply
    assert backend.snapshot()[1]["status"] == "TODO"


def test_unknown_task_title(agent):
    result = agent.run("close the deploy pipeline")
    assert result.reply == 'I couldn\'t find a task matching "the deploy pipeline".'


def test_api_error_reaches_the_reply(agent):
    paused = agent.run("delete task 42")
    assert agent.resume(paused.thread_id, approved=True).reply == "Task 42 does not exist."


def test_parallel_calls_in_one_turn(agent, backend):
    result = agent.run("close tasks 1 and 2")
    assert [c.args["task_id"] for c in result.tool_calls] == [1, 2]
    assert result.model_turns == 2
    assert {backend.snapshot()[i]["status"] for i in (1, 2)} == {"DONE"}


def test_history_is_passed_through(agent):
    history = [HumanMessage("show my tasks"), AIMessage("4 tasks...")]
    result = agent.run("what is task 3?", history)
    assert [c.name for c in result.tool_calls] == ["get_task"]
    # The assistant turn in the history is not one of this request's model turns.
    assert result.model_turns == 2


class LoopingModel(BaseChatModel):
    """Always asks for another tool call, like a model stuck in a loop."""

    seen: list[Any] = []

    @property
    def _llm_type(self) -> str:
        return "looping"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(messages)
        call = {"name": "list_tasks", "args": {}, "id": f"c{len(self.seen)}", "type": "tool_call"}
        return ChatResult(generations=[ChatGeneration(message=AIMessage("", tool_calls=[call]))])


def test_step_limit_stops_a_looping_model(client):
    model = LoopingModel(seen=[])
    result = TasksAgent(model, build_tools(client), today=lambda: TODAY, max_steps=3).run("show tasks")
    assert result.stopped and "stopped after 3 steps" in result.reply
    assert len(model.seen) == 3


def test_system_prompt_carries_today(client):
    model = LoopingModel(seen=[])
    TasksAgent(model, build_tools(client), today=lambda: TODAY, max_steps=1).run("hi")
    system = model.seen[0][0]
    assert isinstance(system, SystemMessage)
    assert "Today is 2026-12-29 (Tuesday)" in system.content


def test_build_model():
    assert isinstance(build_model("offline"), OfflineChatModel)
    with pytest.raises(ValueError):
        build_model("nope")
