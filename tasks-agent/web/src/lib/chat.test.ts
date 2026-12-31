import type { ChatEvent } from "../api/types";
import { MAX_HISTORY, describePending, historyOf, initialState, reducer, type ChatState } from "./chat";

function play(state: ChatState, ...events: ChatEvent[]): ChatState {
  return events.reduce((s, event) => reducer(s, { type: "event", event }), state);
}

describe("reducer", () => {
  it("adds the user turn and an empty streaming reply", () => {
    const state = reducer(initialState, { type: "send", text: "show my tasks" });
    expect(state.busy).toBe(true);
    expect(state.messages.map((m) => [m.role, m.text, m.status])).toEqual([
      ["user", "show my tasks", "done"],
      ["assistant", "", "streaming"],
    ]);
  });

  it("builds the trace and the reply from events", () => {
    const sent = reducer(initialState, { type: "send", text: "close the login bug" });
    const state = play(
      sent,
      { type: "tool_call", id: "a", name: "list_tasks", args: {} },
      { type: "tool_result", id: "a", name: "list_tasks", result: { count: 1 } },
      { type: "tool_call", id: "b", name: "move_task", args: { task_id: 1, status: "DONE" } },
      { type: "token", text: "Closed " },
      { type: "token", text: "#1" },
    );
    const reply = state.messages[1]!;
    expect(reply.text).toBe("Closed #1");
    expect(reply.steps.map((s) => [s.name, s.done])).toEqual([
      ["list_tasks", true],
      ["move_task", false],
    ]);
    expect(state.busy).toBe(true);

    const done = play(state, { type: "done", thread_id: "t", reply: "Closed #1 Fix login bug.", stopped: false });
    expect(done.messages[1]).toMatchObject({ text: "Closed #1 Fix login bug.", status: "done" });
    expect(done.busy).toBe(false);
  });

  it("waits on confirm_required, then streams the rest of the run into the same message", () => {
    const sent = reducer(initialState, { type: "send", text: "delete task 4" });
    const pending = [{ id: "d", name: "delete_task", args: { task_id: 4 } }];
    const waiting = play(
      sent,
      { type: "tool_call", id: "d", name: "delete_task", args: { task_id: 4 } },
      { type: "confirm_required", thread_id: "t1", reply: "Please confirm", pending },
    );
    expect(waiting.messages[1]).toMatchObject({ status: "waiting", threadId: "t1", pending });
    expect(waiting.busy).toBe(false);

    const confirming = reducer(waiting, { type: "confirming" });
    expect(confirming.busy).toBe(true);
    expect(confirming.messages[1]).toMatchObject({ text: "", status: "streaming", pending: [] });
    const settled = play(
      confirming,
      { type: "tool_result", id: "d", name: "delete_task", result: { deleted: 4 } },
      { type: "token", text: "Deleted " },
      { type: "token", text: "task #4." },
      { type: "done", thread_id: "t1", reply: "Deleted task #4.", stopped: false },
    );
    expect(settled.messages[1]).toMatchObject({ text: "Deleted task #4.", status: "done", pending: [] });
    expect(settled.messages[1]!.steps).toEqual([
      { id: "d", name: "delete_task", args: { task_id: 4 }, result: { deleted: 4 }, done: true },
    ]);
    expect(settled.busy).toBe(false);
  });

  it("marks the reply as failed", () => {
    const sent = reducer(initialState, { type: "send", text: "hi" });
    const failed = reducer(sent, { type: "failed", message: "The agent is not reachable." });
    expect(failed.messages[1]).toMatchObject({ status: "error", text: "The agent is not reachable." });
    expect(play(sent, { type: "error", message: "boom" }).messages[1]!.status).toBe("error");
  });

  it("ignores events when the last message is not a reply", () => {
    expect(play(initialState, { type: "token", text: "x" })).toEqual(initialState);
  });
});

describe("historyOf", () => {
  it("keeps finished turns and drops waiting, failed and empty ones", () => {
    let state = reducer(initialState, { type: "send", text: "show my tasks" });
    state = play(state, { type: "done", thread_id: "a", reply: "6 tasks", stopped: false });
    state = reducer(state, { type: "send", text: "delete task 4" });
    state = play(state, { type: "confirm_required", thread_id: "b", reply: "Please confirm", pending: [] });
    state = reducer(state, { type: "send", text: "hi" });
    state = reducer(state, { type: "failed", message: "down" });
    expect(historyOf(state.messages)).toEqual([
      { role: "user", content: "show my tasks" },
      { role: "assistant", content: "6 tasks" },
      { role: "user", content: "delete task 4" },
      { role: "user", content: "hi" },
    ]);
  });

  it("sends at most the API's limit", () => {
    let state = initialState;
    for (let i = 0; i < 15; i++) {
      state = reducer(state, { type: "send", text: `q${i}` });
      state = play(state, { type: "done", thread_id: `${i}`, reply: `a${i}`, stopped: false });
    }
    const history = historyOf(state.messages);
    expect(history).toHaveLength(MAX_HISTORY);
    expect(history.at(-1)).toEqual({ role: "assistant", content: "a14" });
  });
});

describe("describePending", () => {
  it("reads deletes as a sentence", () => {
    expect(describePending({ id: "1", name: "delete_task", args: { task_id: 4 } })).toBe("Delete task #4");
    expect(describePending({ id: "2", name: "archive", args: { all: true } })).toBe('archive({"all":true})');
  });
});
