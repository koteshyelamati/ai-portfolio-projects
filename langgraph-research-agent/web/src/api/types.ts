// Shapes returned by the research agent API (research_agent/service.py).

export type RunState = "awaiting_plan" | "running" | "interrupted" | "done";

export interface Source {
  n: number;
  url: string;
  title: string;
  cited: boolean;
}

export interface ResearchResult {
  question: string;
  report: string;
  answer: string;
  subquestions: string[];
  sources: Source[];
  approved: boolean;
  revisions: number;
  reviewer_feedback: string;
  /** Searches that failed (rate limits, outages); absent from older servers. */
  search_failures?: SearchFailure[];
}

export interface SearchFailure {
  query: string;
  error: string;
}

export interface RunStatus {
  run_id: string;
  status: RunState;
  question: string;
  subquestions: string[];
  result: ResearchResult | null;
}

export interface RunSummary {
  run_id: string;
  status: RunState;
  question: string;
  created_at: string;
  updated_at: string;
  approved: boolean | null;
}

export interface RunPage {
  runs: RunSummary[];
  next_cursor: string | null;
}

export type PlanDecision = { approve: true } | { subquestions: string[] };

// Progress events from the SSE endpoints, one per graph step.
export type NodeEvent =
  | { node: "planner" | "review_plan"; subquestions: string[] }
  | {
      node: "researcher";
      query: string;
      query_index: number | null;
      sources: { url: string; title: string }[];
      summary: string;
    }
  | { node: "writer"; revision: number; draft: string }
  | { node: "critic"; approved?: boolean; feedback?: string; follow_up_queries?: string[] }
  | { node: "finalize"; report: string };

export type StreamEvent =
  | { event: "run"; data: { run_id: string } }
  | { event: "node"; data: NodeEvent }
  | { event: "plan"; data: { run_id: string; question: string; subquestions: string[] } }
  | { event: "done"; data: ResearchResult }
  | { event: "error"; data: { detail: string } };
