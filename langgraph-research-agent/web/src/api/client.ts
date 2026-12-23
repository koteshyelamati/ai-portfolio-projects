import { readEvents } from "./sse";
import type { PlanDecision, RunPage, RunStatus, StreamEvent } from "./types";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export interface ResearchApi {
  listRuns(cursor?: string | null, limit?: number, signal?: AbortSignal): Promise<RunPage>;
  getRun(runId: string, signal?: AbortSignal): Promise<RunStatus>;
  deleteRun(runId: string): Promise<void>;
  streamResearch(question: string, reviewPlan: boolean, signal?: AbortSignal): AsyncGenerator<StreamEvent>;
  streamPlan(runId: string, decision: PlanDecision, signal?: AbortSignal): AsyncGenerator<StreamEvent>;
  streamResume(runId: string, signal?: AbortSignal): AsyncGenerator<StreamEvent>;
}

/** FastAPI errors are `{detail: "..."}` or, for validation, `{detail: [{msg, loc}, ...]}`. */
export function errorMessage(status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail) && detail.length) {
    return detail
      .map((d: { msg?: string; loc?: unknown[] }) => {
        const field = (d.loc ?? []).filter((p) => p !== "body").join(".");
        return field ? `${field}: ${d.msg ?? "invalid"}` : (d.msg ?? "invalid");
      })
      .join("; ");
  }
  return `Request failed (HTTP ${status}).`;
}

async function failure(res: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    // not JSON: fall back to the status
  }
  return new ApiError(res.status, errorMessage(res.status, body));
}

const KNOWN_EVENTS = new Set(["run", "node", "plan", "done", "error"]);

export function createClient(baseUrl = "", fetchImpl: typeof fetch = (...args) => fetch(...args)): ResearchApi {
  const url = (path: string) => `${baseUrl.replace(/\/$/, "")}${path}`;
  const id = (runId: string) => encodeURIComponent(runId);

  async function json<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await fetchImpl(url(path), init);
    if (!res.ok) throw await failure(res);
    return (await res.json()) as T;
  }

  async function* stream(path: string, body: unknown, signal?: AbortSignal): AsyncGenerator<StreamEvent> {
    const res = await fetchImpl(url(path), {
      method: "POST",
      headers: { "content-type": "application/json", accept: "text/event-stream" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
    if (!res.ok) throw await failure(res); // validation and state errors come back before streaming
    if (!res.body) throw new ApiError(res.status, "The server sent no event stream.");
    for await (const raw of readEvents(res.body)) {
      if (!KNOWN_EVENTS.has(raw.event)) continue;
      yield { event: raw.event, data: JSON.parse(raw.data) } as StreamEvent;
    }
  }

  return {
    listRuns(cursor, limit = 20, signal) {
      const params = new URLSearchParams({ limit: String(limit) });
      if (cursor) params.set("cursor", cursor);
      return json<RunPage>(`/research?${params}`, { signal });
    },
    getRun(runId, signal) {
      return json<RunStatus>(`/research/${id(runId)}`, { signal });
    },
    async deleteRun(runId) {
      const res = await fetchImpl(url(`/research/${id(runId)}`), { method: "DELETE" });
      if (!res.ok) throw await failure(res);
    },
    streamResearch(question, reviewPlan, signal) {
      return stream("/research/stream", { question, review_plan: reviewPlan }, signal);
    },
    streamPlan(runId, decision, signal) {
      return stream(`/research/${id(runId)}/plan/stream`, decision, signal);
    },
    streamResume(runId, signal) {
      return stream(`/research/${id(runId)}/resume/stream`, undefined, signal);
    },
  };
}
