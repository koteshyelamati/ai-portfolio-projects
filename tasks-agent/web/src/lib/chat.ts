// Chat state as a pure reducer, so the streaming and confirm flows are testable without React.

import type { ChatEvent, ChatResponse, PendingCall, Role, Turn } from "../api/types";

export interface ToolStep {
  id: string;
  name: string;
  args: Record<string, unknown>;
  result?: unknown;
  done: boolean;
}

export type MessageStatus = "streaming" | "waiting" | "done" | "error";

export interface Message {
  id: number;
  role: Role;
  text: string;
  steps: ToolStep[];
  status: MessageStatus;
  pending: PendingCall[];
  threadId?: string;
  stopped?: boolean;
}

export interface ChatState {
  messages: Message[];
  busy: boolean;
}

export type Action =
  | { type: "send"; text: string }
  | { type: "event"; event: ChatEvent }
  | { type: "confirming" }
  | { type: "confirmed"; response: ChatResponse }
  | { type: "failed"; message: string };

export const MAX_HISTORY = 20; // the API rejects longer histories

export const initialState: ChatState = { messages: [], busy: false };

function updateLast(state: ChatState, change: (m: Message) => Message): Message[] {
  const last = state.messages[state.messages.length - 1];
  if (!last || last.role !== "assistant") return state.messages;
  return [...state.messages.slice(0, -1), change(last)];
}

function applyEvent(message: Message, event: ChatEvent): Message {
  switch (event.type) {
    case "token":
      return { ...message, text: message.text + event.text };
    case "tool_call":
      return { ...message, steps: [...message.steps, { id: event.id, name: event.name, args: event.args, done: false }] };
    case "tool_result":
      return {
        ...message,
        steps: message.steps.map((s) => (s.id === event.id ? { ...s, result: event.result, done: true } : s)),
      };
    case "confirm_required":
      return { ...message, text: event.reply, pending: event.pending, threadId: event.thread_id, status: "waiting" };
    case "done":
      return { ...message, text: event.reply, threadId: event.thread_id, stopped: event.stopped, status: "done" };
    case "error":
      return { ...message, text: event.message, status: "error" };
  }
}

export function reducer(state: ChatState, action: Action): ChatState {
  switch (action.type) {
    case "send": {
      const id = state.messages.length;
      const user: Message = { id, role: "user", text: action.text, steps: [], status: "done", pending: [] };
      const reply: Message = { id: id + 1, role: "assistant", text: "", steps: [], status: "streaming", pending: [] };
      return { messages: [...state.messages, user, reply], busy: true };
    }
    case "event": {
      const messages = updateLast(state, (m) => applyEvent(m, action.event));
      const finished = ["done", "confirm_required", "error"].includes(action.event.type);
      return { messages, busy: finished ? false : state.busy };
    }
    case "confirming":
      return { ...state, busy: true };
    case "confirmed": {
      const { response } = action;
      const messages = updateLast(state, (m) => ({
        ...m,
        text: response.reply,
        // The confirm response carries every call of the request, now with results.
        steps: response.tool_calls.map((c, i) => ({ id: m.steps[i]?.id ?? `call-${i}`, ...c, done: true })),
        pending: response.pending,
        status: response.pending.length ? "waiting" : "done",
        stopped: response.stopped,
      }));
      return { messages, busy: false };
    }
    case "failed":
      return {
        messages: updateLast(state, (m) => ({ ...m, text: action.message, status: "error", pending: [] })),
        busy: false,
      };
  }
}

/** Earlier turns to send with the next message: finished ones only, newest last. */
export function historyOf(messages: Message[]): Turn[] {
  return messages
    .filter((m) => m.status === "done" && m.text.trim())
    .map((m) => ({ role: m.role, content: m.text }))
    .slice(-MAX_HISTORY);
}

/** "delete task 4" for the confirm prompt; other tools as name(args). */
export function describePending(call: PendingCall): string {
  if (call.name === "delete_task" && "task_id" in call.args) return `Delete task #${String(call.args.task_id)}`;
  return `${call.name}(${JSON.stringify(call.args)})`;
}
