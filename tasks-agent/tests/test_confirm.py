import sqlite3

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.sqlite import SqliteSaver

from tasks_agent.agent import NothingPending, TasksAgent
from tasks_agent.offline_model import OfflineChatModel
from tasks_agent.tools import build_tools

from .conftest import TODAY


def make_agent(client, **kwargs) -> TasksAgent:
    return TasksAgent(OfflineChatModel(today=lambda: TODAY), build_tools(client), today=lambda: TODAY, **kwargs)


@pytest.fixture
def agent(client):
    return make_agent(client)


def test_delete_pauses_without_touching_the_board(agent, backend):
    before = backend.snapshot()
    result = agent.run("delete task 4")
    assert result.awaiting_confirmation
    assert [(p.name, p.args) for p in result.pending] == [("delete_task", {"task_id": 4})]
    assert result.reply == "Please confirm: delete task 4. Approve or reject?"
    assert result.tool_calls == []  # the paused call has no result yet
    assert backend.snapshot() == before
    assert agent.pending(result.thread_id) == result.pending


def test_approve_runs_the_delete_and_drops_the_thread(agent, backend):
    paused = agent.run("delete task 4")
    done = agent.resume(paused.thread_id, approved=True)
    assert done.reply == "Deleted task #4."
    assert [(c.name, c.result) for c in done.tool_calls] == [("delete_task", {"deleted": 4})]
    assert not done.awaiting_confirmation and done.thread_id == paused.thread_id
    assert 4 not in backend.snapshot()
    assert agent.pending(paused.thread_id) == []
    with pytest.raises(NothingPending):
        agent.resume(paused.thread_id, approved=True)


def test_reject_keeps_the_task(agent, backend):
    before = backend.snapshot()
    paused = agent.run("delete task 4")
    done = agent.resume(paused.thread_id, approved=False)
    assert done.reply == "Not confirmed, so I did not delete task 4."
    assert done.tool_calls[0].result["error"] == "rejected"
    assert backend.snapshot() == before


def test_delete_by_title_looks_up_first_then_pauses(agent, backend):
    paused = agent.run("delete the release notes")
    assert [c.name for c in paused.tool_calls] == ["list_tasks"]
    assert paused.pending[0].args == {"task_id": 2}
    done = agent.resume(paused.thread_id, approved=True)
    assert [c.name for c in done.tool_calls] == ["list_tasks", "delete_task"]
    assert done.model_turns == 3
    assert 2 not in backend.snapshot()


def test_resume_unknown_thread(agent):
    with pytest.raises(NothingPending):
        agent.resume("no-such-thread", approved=True)


def test_reads_and_safe_writes_do_not_pause(agent):
    for request in ("show my tasks", "close task 1", "create a task called \"Delete old logs\""):
        assert not agent.run(request).awaiting_confirmation


def test_finished_threads_are_not_kept(agent):
    result = agent.run("show my tasks")
    assert agent.checkpointer.get_tuple({"configurable": {"thread_id": result.thread_id}}) is None


def test_confirmation_can_be_turned_off(client, backend):
    result = make_agent(client, confirm=frozenset()).run("delete task 4")
    assert result.reply == "Deleted task #4." and 4 not in backend.snapshot()


class MixedTurnModel(BaseChatModel):
    """Closes task 1 and deletes task 2 in one turn, then reports the tool results."""

    @property
    def _llm_type(self) -> str:
        return "mixed"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if isinstance(messages[-1], ToolMessage):
            text = " | ".join(str(m.content) for m in messages if isinstance(m, ToolMessage))
            return ChatResult(generations=[ChatGeneration(message=AIMessage(text))])
        calls = [
            {"name": "move_task", "args": {"task_id": 1, "status": "DONE"}, "id": "m1", "type": "tool_call"},
            {"name": "delete_task", "args": {"task_id": 2}, "id": "d1", "type": "tool_call"},
        ]
        return ChatResult(generations=[ChatGeneration(message=AIMessage("", tool_calls=calls))])


def test_rejecting_a_mixed_turn_still_runs_the_safe_call(client, backend):
    agent = TasksAgent(MixedTurnModel(), build_tools(client), today=lambda: TODAY)
    paused = agent.run("close 1, delete 2")
    assert [p.name for p in paused.pending] == ["delete_task"]
    assert backend.snapshot()[1]["status"] == "TODO"  # nothing in the turn runs before the decision
    done = agent.resume(paused.thread_id, approved=False)
    assert [c.name for c in done.tool_calls] == ["move_task", "delete_task"]
    assert done.tool_calls[1].result["error"] == "rejected"
    assert backend.snapshot()[1]["status"] == "DONE" and 2 in backend.snapshot()


def test_a_paused_thread_survives_a_restart_with_sqlite(client, backend, tmp_path):
    db = tmp_path / "threads.sqlite"
    first = sqlite3.connect(db, check_same_thread=False)
    paused = make_agent(client, checkpointer=SqliteSaver(first)).run("delete task 4")
    first.close()

    second = sqlite3.connect(db, check_same_thread=False)
    restarted = make_agent(client, checkpointer=SqliteSaver(second))
    assert [p.args for p in restarted.pending(paused.thread_id)] == [{"task_id": 4}]
    assert restarted.resume(paused.thread_id, approved=True).reply == "Deleted task #4."
    second.close()
    assert 4 not in backend.snapshot()


def test_two_confirms_at_once_run_the_delete_once(agent, backend):
    from concurrent.futures import ThreadPoolExecutor

    paused = agent.run("delete task 4")

    def resume():
        try:
            return agent.resume(paused.thread_id, approved=True).reply
        except NothingPending:
            return "nothing pending"

    with ThreadPoolExecutor(4) as pool:
        replies = sorted(pool.map(lambda _: resume(), range(4)))
    assert replies == ["Deleted task #4."] + ["nothing pending"] * 3


def test_resume_stream_claims_the_thread_until_its_events_are_read(agent, backend):
    paused = agent.run("delete task 4")
    events = agent.resume_stream(paused.thread_id, approved=True)
    with pytest.raises(NothingPending):  # a second confirm while the first is streaming
        agent.resume(paused.thread_id, approved=True)
    assert list(events)[-1] == ("done", {"thread_id": paused.thread_id, "reply": "Deleted task #4.", "stopped": False})
    with pytest.raises(NothingPending):
        agent.resume_stream(paused.thread_id, approved=True)


def test_a_failed_resume_releases_its_claim(client, backend):
    agent = make_agent(client)
    paused = agent.run("delete task 4")
    original = agent._invoke

    def broken(payload, thread_id):
        raise RuntimeError("network down")

    agent._invoke = broken
    with pytest.raises(RuntimeError):
        agent.resume(paused.thread_id, approved=True)
    agent._invoke = original
    assert agent.resume(paused.thread_id, approved=True).reply == "Deleted task #4."
