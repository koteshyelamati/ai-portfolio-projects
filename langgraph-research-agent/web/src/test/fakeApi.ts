import { ApiError, type ResearchApi } from "../api/client";
import type { PlanDecision, ResearchResult, RunPage, RunStatus, StreamEvent } from "../api/types";

export const result: ResearchResult = {
  question: "What is RAG?",
  report: "",
  answer: "**What is RAG?** RAG grounds answers in retrieved documents [1].\n\nIt depends on retrieval quality [2].",
  subquestions: ["What is RAG?", "How does RAG work?"],
  sources: [
    { n: 1, url: "https://offline.example/rag", title: "Retrieval-augmented generation", cited: true },
    { n: 2, url: "https://offline.example/vector", title: "Vector databases", cited: true },
    { n: 3, url: "https://offline.example/agents", title: "Agents", cited: false },
  ],
  approved: true,
  revisions: 1,
  reviewer_feedback: "",
};

export function finishedRun(runId = "r1"): StreamEvent[] {
  return [
    { event: "run", data: { run_id: runId } },
    { event: "node", data: { node: "planner", subquestions: result.subquestions } },
    { event: "node", data: { node: "researcher", query: "What is RAG?", query_index: 0, sources: [{ url: "u", title: "t" }], summary: "" } },
    { event: "node", data: { node: "writer", revision: 1, draft: result.answer } },
    { event: "node", data: { node: "critic", approved: true, feedback: "", follow_up_queries: [] } },
    { event: "done", data: result },
  ];
}

async function* emit(events: StreamEvent[]): AsyncGenerator<StreamEvent> {
  for (const e of events) {
    await Promise.resolve();
    yield e;
  }
}

// eslint-disable-next-line require-yield -- a stream that fails before its first event
async function* reject(err: Error): AsyncGenerator<StreamEvent> {
  await Promise.resolve();
  throw err;
}

/** A scriptable ResearchApi: set what each call returns, inspect what was sent. */
export class FakeApi implements ResearchApi {
  pages: RunPage[] = [{ runs: [], next_cursor: null }];
  runs = new Map<string, RunStatus>();
  research: StreamEvent[] = finishedRun();
  plan: StreamEvent[] | ApiError = finishedRun();
  resumed: StreamEvent[] = finishedRun();
  sent: { question?: string; reviewPlan?: boolean; decisions: PlanDecision[]; deleted: string[]; cursors: (string | null | undefined)[] } = {
    decisions: [],
    deleted: [],
    cursors: [],
  };

  async listRuns(cursor?: string | null): Promise<RunPage> {
    this.sent.cursors.push(cursor);
    const page = cursor ? this.pages[1] : this.pages[0];
    return page ?? { runs: [], next_cursor: null };
  }

  async getRun(runId: string): Promise<RunStatus> {
    const run = this.runs.get(runId);
    if (!run) throw new ApiError(404, "Unknown run id.");
    return run;
  }

  async deleteRun(runId: string): Promise<void> {
    this.sent.deleted.push(runId);
  }

  streamResearch(question: string, reviewPlan: boolean) {
    this.sent.question = question;
    this.sent.reviewPlan = reviewPlan;
    return emit(this.research);
  }

  streamPlan(_runId: string, decision: PlanDecision) {
    this.sent.decisions.push(decision);
    return this.plan instanceof ApiError ? reject(this.plan) : emit(this.plan);
  }

  streamResume() {
    return emit(this.resumed);
  }
}
