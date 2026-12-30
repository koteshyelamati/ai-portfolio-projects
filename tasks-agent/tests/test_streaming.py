from typing import Any, Iterator

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult

from tasks_agent.agent import TasksAgent, text_of
from tasks_agent.offline_model import OfflineChatModel
from tasks_agent.streaming import sse
from tasks_agent.tools import build_tools

from .conftest import TODAY


@pytest.fixture
def agent(client):
    return TasksAgent(OfflineChatModel(today=lambda: TODAY), build_tools(client), today=lambda: TODAY)


def names(events):
    return [name for name, _ in events]


@pytest.mark.parametrize(
    ("content", "text"),
    [
        ("plain", "plain"),
        ([{"type": "text", "text": "Hel"}, {"type": "text", "text": "lo"}], "Hello"),
        ([{"type": "tool_use", "id": "t", "input": {}}, {"type": "text", "text": "ok"}], "ok"),
        ([{"type": "thinking", "thinking": "hmm"}, "raw"], "raw"),
        ([{"type": "text", "text": None}], ""),
        (None, ""),
    ],
)
def test_text_of(content, text):
    assert text_of(content) == text


def test_tool_round_events_in_order(agent):
    events = list(agent.stream("close the login bug"))
    kinds = names(events)
    assert kinds[:4] == ["tool_call", "tool_result", "tool_call", "tool_result"]
    assert kinds[-1] == "done" and "token" in kinds
    calls = [data for name, data in events if name == "tool_call"]
    results = [data for name, data in events if name == "tool_result"]
    assert [c["id"] for c in calls] == [r["id"] for r in results]
    assert calls[1] == {"id": calls[1]["id"], "name": "move_task", "args": {"task_id": 1, "status": "DONE"}}
    assert results[1]["result"]["moved"]["status"] == "DONE"
    done = events[-1][1]
    assert done["reply"] == "Closed #1 Fix login bug." and done["stopped"] is False
    assert "".join(d["text"] for n, d in events if n == "token") == done["reply"]


def test_offline_model_streams_word_by_word(agent):
    tokens = [d["text"] for n, d in agent.stream("close task 1") if n == "token"]
    assert tokens == ["Closed ", "#1 ", "Fix ", "login ", "bug."]


def test_offline_tool_call_chunks_merge_into_the_same_calls(agent, backend):
    # Streaming and invoke produce the same calls, so the trace and the board agree.
    streamed = [d for n, d in agent.stream("close tasks 1 and 2") if n == "tool_call"]
    assert [(c["name"], c["args"]) for c in streamed] == [
        ("move_task", {"task_id": 1, "status": "DONE"}),
        ("move_task", {"task_id": 2, "status": "DONE"}),
    ]
    assert {backend.snapshot()[i]["status"] for i in (1, 2)} == {"DONE"}


def test_a_delete_ends_the_stream_with_confirm_required(agent, backend):
    events = list(agent.stream("delete task 4"))
    assert names(events) == ["tool_call", "confirm_required"]
    pause = events[-1][1]
    assert pause["pending"][0]["args"] == {"task_id": 4}
    assert pause["reply"] == "Please confirm: delete task 4. Approve or reject?"
    assert 4 in backend.snapshot()
    # The thread is kept, so the confirm endpoint can finish it.
    assert agent.resume(pause["thread_id"], approved=True).reply == "Deleted task #4."


def test_a_rejected_delete_after_a_stream(agent, backend):
    pause = list(agent.stream("delete task 4"))[-1][1]
    assert agent.resume(pause["thread_id"], approved=False).tool_calls[0].result["error"] == "rejected"
    assert 4 in backend.snapshot()


def test_finished_streams_drop_their_thread(agent):
    done = list(agent.stream("show my tasks"))[-1][1]
    assert agent.checkpointer.get_tuple({"configurable": {"thread_id": done["thread_id"]}}) is None


class BlockStreamingModel(BaseChatModel):
    """Streams its reply as lists of content blocks, the way Anthropic models do."""

    @property
    def _llm_type(self) -> str:
        return "blocks"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage([{"type": "text", "text": "Hi there"}]))])

    def _stream(self, messages, stop=None, run_manager=None, **kwargs) -> Iterator[ChatGenerationChunk]:
        for piece in ("Hi", " there"):
            chunk = AIMessageChunk(content=[{"type": "text", "text": piece, "index": 0}])
            if run_manager:
                run_manager.on_llm_new_token(piece, chunk=ChatGenerationChunk(message=chunk))
            yield ChatGenerationChunk(message=chunk)


def test_content_block_chunks_stream_as_text(client):
    agent = TasksAgent(BlockStreamingModel(), build_tools(client), today=lambda: TODAY)
    events = list(agent.stream("hello"))
    tokens = [d["text"] for n, d in events if n == "token"]
    assert tokens == ["Hi", " there"]
    assert events[-1] == ("done", {"thread_id": events[-1][1]["thread_id"], "reply": "Hi there", "stopped": False})
    # The non-streaming path reads the same content as text, not as a list repr.
    assert agent.run("hello").reply == "Hi there"


class LoopingModel(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "looping"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        call: dict[str, Any] = {"name": "list_tasks", "args": {}, "id": f"c{len(messages)}", "type": "tool_call"}
        return ChatResult(generations=[ChatGeneration(message=AIMessage("", tool_calls=[call]))])


def test_step_limit_in_a_stream(client):
    agent = TasksAgent(LoopingModel(), build_tools(client), today=lambda: TODAY, max_steps=2)
    events = list(agent.stream("show tasks"))
    assert names(events).count("tool_call") == 2
    assert events[-1][1]["stopped"] is True and "stopped after 2 steps" in events[-1][1]["reply"]


def test_sse_format():
    assert sse("token", {"text": "a\nb"}) == 'event: token\ndata: {"text":"a\\nb"}\n\n'
    assert sse("done", {"reply": "héllo"}).endswith('{"reply":"héllo"}\n\n')
