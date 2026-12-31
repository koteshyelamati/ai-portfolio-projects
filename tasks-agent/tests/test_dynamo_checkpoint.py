"""DynamoDBSaver against moto: the agent's confirm flow across two instances, TTL and deletes."""

import time

import boto3
import pytest
from moto import mock_aws

from tasks_agent.agent import NothingPending, TasksAgent
from tasks_agent.dynamo_checkpoint import DynamoDBSaver
from tasks_agent.offline_model import OfflineChatModel
from tasks_agent.tools import build_tools

from .conftest import TODAY

TABLE = "tasks-agent-checkpoints"


@pytest.fixture
def table(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-west-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with mock_aws():
        resource = boto3.resource("dynamodb")
        created = resource.create_table(
            TableName=TABLE,
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
            AttributeDefinitions=[
                {"AttributeName": "pk", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        yield created


class Clock:
    def __init__(self) -> None:
        self.offset = 0.0

    def __call__(self) -> float:
        return time.time() + self.offset


def make_agent(client, saver, **kwargs) -> TasksAgent:
    model = OfflineChatModel(today=lambda: TODAY)
    return TasksAgent(model, build_tools(client), today=lambda: TODAY, checkpointer=saver, **kwargs)


def items(table) -> list[dict]:
    return table.scan()["Items"]


def test_a_delete_paused_on_one_instance_is_approved_on_another(table, client, backend):
    # Two Lambda instances: separate agents and savers, one table.
    first = make_agent(client, DynamoDBSaver(table))
    second = make_agent(client, DynamoDBSaver(table))
    paused = first.run("delete task 4")
    assert paused.awaiting_confirmation
    assert 4 in backend.snapshot()
    assert [p.args for p in second.pending(paused.thread_id)] == [{"task_id": 4}]
    done = second.resume(paused.thread_id, approved=True)
    assert done.reply == "Deleted task #4."
    assert 4 not in backend.snapshot()
    assert items(table) == []  # finished threads are deleted


def test_reject_keeps_the_task_and_cleans_up(table, client, backend):
    agent = make_agent(client, DynamoDBSaver(table))
    paused = agent.run("delete task 2")
    done = agent.resume(paused.thread_id, approved=False)
    assert "did not delete task 2" in done.reply
    assert 2 in backend.snapshot()
    assert items(table) == []


def test_runs_without_a_pause_leave_nothing_behind(table, client):
    agent = make_agent(client, DynamoDBSaver(table))
    result = agent.run("what is overdue?")
    assert not result.awaiting_confirmation and "#1" in result.reply
    assert items(table) == []


def test_streamed_pause_can_be_confirmed(table, client, backend):
    agent = make_agent(client, DynamoDBSaver(table))
    events = list(agent.stream("delete task 3"))
    name, data = events[-1]
    assert name == "confirm_required"
    assert agent.resume(data["thread_id"], approved=True).reply == "Deleted task #3."


def test_items_carry_a_ttl_and_expired_ones_are_ignored(table, client, backend):
    clock = Clock()
    saver = DynamoDBSaver(table, ttl_seconds=300, clock=clock)
    agent = make_agent(client, saver, pause_ttl=None)  # only the saver's TTL applies here
    paused = agent.run("delete task 4")
    stored = items(table)
    assert stored and all(abs(int(i["expires_at"]) - (time.time() + 300)) < 5 for i in stored)
    assert {i["sk"][:2] for i in stored} == {"c#", "w#"}
    clock.offset = 301  # DynamoDB has not deleted them yet, but they are past their TTL
    assert saver.get_tuple({"configurable": {"thread_id": paused.thread_id}}) is None
    assert list(saver.list({"configurable": {"thread_id": paused.thread_id}})) == []
    with pytest.raises(NothingPending):
        agent.resume(paused.thread_id, approved=True)
    assert 4 in backend.snapshot()


def test_list_is_newest_first_with_before_and_limit(table, client):
    saver = DynamoDBSaver(table)
    agent = make_agent(client, saver)
    paused = agent.run("delete task 4")
    config = {"configurable": {"thread_id": paused.thread_id}}
    found = list(saver.list(config))
    ids = [c.config["configurable"]["checkpoint_id"] for c in found]
    assert len(ids) >= 2 and ids == sorted(ids, reverse=True)
    assert found[0].checkpoint == saver.get_tuple(config).checkpoint
    assert [c.config["configurable"]["checkpoint_id"] for c in saver.list(config, limit=1)] == ids[:1]
    older = list(saver.list(config, before=found[0].config))
    assert [c.config["configurable"]["checkpoint_id"] for c in older] == ids[1:]
    assert found[1].config == found[0].parent_config
    sources = {c.metadata.get("source") for c in saver.list(config, filter={"source": "input"})}
    assert sources == {"input"}


def test_get_tuple_by_checkpoint_id_and_pending_writes(table, client):
    saver = DynamoDBSaver(table)
    agent = make_agent(client, saver)
    paused = agent.run("delete task 4")
    latest = saver.get_tuple({"configurable": {"thread_id": paused.thread_id}})
    again = saver.get_tuple(latest.config)
    assert again.checkpoint["id"] == latest.checkpoint["id"]
    # The interrupt is stored as a pending write on the newest checkpoint.
    assert any(channel == "__interrupt__" for _, channel, _ in latest.pending_writes)


def test_delete_thread_removes_only_that_thread(table, client):
    saver = DynamoDBSaver(table)
    agent = make_agent(client, saver)
    one = agent.run("delete task 4")
    two = agent.run("delete task 3")
    saver.delete_thread(one.thread_id)
    assert {i["pk"] for i in items(table)} == {two.thread_id}
    assert agent.pending(two.thread_id)


def test_ordinary_writes_are_not_overwritten(table):
    saver = DynamoDBSaver(table)
    config = {"configurable": {"thread_id": "t1", "checkpoint_ns": "", "checkpoint_id": "c1"}}
    saver.put_writes(config, [("messages", "first")], task_id="task")
    saver.put_writes(config, [("messages", "second")], task_id="task")
    saver.put_writes(config, [("__error__", "e1")], task_id="task")
    saver.put_writes(config, [("__error__", "e2")], task_id="task")
    writes = {(c, v) for _, c, v in saver._writes("t1", "", "c1")}
    assert writes == {("messages", "first"), ("__error__", "e2")}


def test_versions_increase():
    saver = DynamoDBSaver(table=None)
    one = saver.get_next_version(None)
    two = saver.get_next_version(one)
    assert one < two and two.startswith("0" * 31 + "2.")
