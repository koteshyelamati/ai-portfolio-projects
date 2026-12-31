"""Paused deletes expire after ``pause_ttl`` seconds and abandoned threads are swept."""

import time

import pytest

from tasks_agent.agent import NothingPending, TasksAgent
from tasks_agent.offline_model import OfflineChatModel
from tasks_agent.tools import build_tools

from .conftest import TODAY


class Clock:
    """Real time plus an offset, so checkpoint timestamps (real time) can be made old."""

    def __init__(self) -> None:
        self.offset = 0.0

    def __call__(self) -> float:
        return time.time() + self.offset


@pytest.fixture
def clock() -> Clock:
    return Clock()


def make_agent(client, clock, **kwargs) -> TasksAgent:
    model = OfflineChatModel(today=lambda: TODAY)
    return TasksAgent(model, build_tools(client), today=lambda: TODAY, clock=clock, **kwargs)


def threads(agent: TasksAgent) -> set[str]:
    return {c.config["configurable"]["thread_id"] for c in agent.checkpointer.list(None)}


def test_a_fresh_pause_can_still_be_confirmed(client, backend, clock):
    agent = make_agent(client, clock, pause_ttl=60)
    paused = agent.run("delete task 4")
    clock.offset = 59
    assert agent.resume(paused.thread_id, approved=True).reply == "Deleted task #4."
    assert 4 not in backend.snapshot()


def test_an_expired_pause_is_gone_and_the_delete_never_runs(client, backend, clock):
    agent = make_agent(client, clock, pause_ttl=60)
    paused = agent.run("delete task 4")
    clock.offset = 61
    assert agent.pending(paused.thread_id) == []
    with pytest.raises(NothingPending):
        agent.resume(paused.thread_id, approved=True)
    assert 4 in backend.snapshot()
    assert paused.thread_id not in threads(agent)


def test_expire_paused_deletes_only_old_threads(client, clock):
    agent = make_agent(client, clock, pause_ttl=60)
    old = agent.run("delete task 4")
    time.sleep(0.3)  # checkpoints carry real timestamps, so make the second one younger
    young = agent.run("delete task 3")
    clock.offset = 59.85  # old is ~60.15 s old, young ~59.85 s
    assert agent.expire_paused() == 1
    assert threads(agent) == {young.thread_id}
    assert agent.pending(young.thread_id)
    assert old.thread_id not in threads(agent)


def test_run_sweeps_abandoned_threads_at_most_once_a_minute(client, clock):
    agent = make_agent(client, clock, pause_ttl=60)
    abandoned = agent.run("delete task 4")  # first run sweeps an empty saver
    clock.offset = 61
    kept = agent.run("delete task 3")  # a minute later: sweeps, removing the abandoned pause
    assert threads(agent) == {kept.thread_id}
    assert abandoned.thread_id not in threads(agent)
    clock.offset = 61 + 30
    agent.run("what is overdue?")  # 30 s after the last sweep: no sweep, nothing removed
    assert threads(agent) == {kept.thread_id}


def test_no_ttl_keeps_pauses(client, backend, clock):
    agent = make_agent(client, clock, pause_ttl=None)
    paused = agent.run("delete task 4")
    clock.offset = 10**6
    assert agent.expire_paused() == 0
    assert agent.resume(paused.thread_id, approved=True).reply == "Deleted task #4."


def test_checkpointers_that_expire_items_are_not_swept(client, clock):
    agent = make_agent(client, clock, pause_ttl=60)
    agent.checkpointer.expires_items = True  # like the DynamoDB saver
    paused = agent.run("delete task 4")
    clock.offset = 120
    agent.run("what is overdue?")
    assert paused.thread_id in threads(agent)  # left for the saver's own TTL
    assert agent.pending(paused.thread_id) == []  # but it still can't be confirmed
