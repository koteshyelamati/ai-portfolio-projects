// Shapes of the tasks-agent API (tasks_agent/api.py and tasks_agent/streaming.py).

export type Role = "user" | "assistant";

export interface Turn {
  role: Role;
  content: string;
}

export interface PendingCall {
  id: string;
  name: string;
  args: Record<string, unknown>;
}

export interface ToolCallOut {
  name: string;
  args: Record<string, unknown>;
  result: unknown;
}

export interface ChatResponse {
  reply: string;
  tool_calls: ToolCallOut[];
  stopped: boolean;
  thread_id: string | null;
  pending: PendingCall[];
}

export type ChatEvent =
  | { type: "token"; text: string }
  | { type: "tool_call"; id: string; name: string; args: Record<string, unknown> }
  | { type: "tool_result"; id: string; name: string; result: unknown }
  | { type: "confirm_required"; thread_id: string; reply: string; pending: PendingCall[] }
  | { type: "done"; thread_id: string; reply: string; stopped: boolean }
  | { type: "error"; message: string };
