import { readEvents } from "./sse";
import type { ChatEvent, ChatResponse, Turn } from "./types";

const KNOWN = new Set(["token", "tool_call", "tool_result", "confirm_required", "done", "error"]);

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function failure(response: Response): Promise<ApiError> {
  let message = `Request failed (${response.status})`;
  try {
    const body = await response.json();
    if (typeof body?.detail === "string") message = body.detail;
    else if (Array.isArray(body?.detail)) message = "The request was not valid";
  } catch {
    // not JSON; keep the status message
  }
  return new ApiError(response.status, message);
}

async function* postEvents(
  url: string,
  body: unknown,
  signal: AbortSignal | undefined,
  fetchImpl: typeof fetch,
): AsyncGenerator<ChatEvent> {
  const response = await fetchImpl(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok || !response.body) throw await failure(response);
  for await (const raw of readEvents(response.body)) {
    if (!KNOWN.has(raw.event)) continue;
    yield { type: raw.event, ...JSON.parse(raw.data) } as ChatEvent;
  }
}

/** POST /chat/stream and yield its events; unknown event names are skipped. */
export function streamChat(
  message: string,
  history: Turn[],
  signal?: AbortSignal,
  fetchImpl: typeof fetch = fetch,
): AsyncGenerator<ChatEvent> {
  return postEvents("/chat/stream", { message, history }, signal, fetchImpl);
}

/** POST /chat/{thread_id}/confirm/stream: approve or reject, then stream the rest of the run. */
export function streamConfirm(
  threadId: string,
  approved: boolean,
  signal?: AbortSignal,
  fetchImpl: typeof fetch = fetch,
): AsyncGenerator<ChatEvent> {
  return postEvents(`/chat/${encodeURIComponent(threadId)}/confirm/stream`, { approved }, signal, fetchImpl);
}

/** POST /chat/{thread_id}/confirm: approve or reject and get the whole reply as JSON. */
export async function confirm(
  threadId: string,
  approved: boolean,
  fetchImpl: typeof fetch = fetch,
): Promise<ChatResponse> {
  const response = await fetchImpl(`/chat/${encodeURIComponent(threadId)}/confirm`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ approved }),
  });
  if (!response.ok) throw await failure(response);
  return (await response.json()) as ChatResponse;
}
