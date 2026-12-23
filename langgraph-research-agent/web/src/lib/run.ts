// What the page shows for one run, built from stream events or a fetched run status.

import type { NodeEvent, ResearchResult, RunStatus, StreamEvent } from "../api/types";

export type Phase = "idle" | "running" | "awaiting_plan" | "done" | "interrupted" | "error";

export interface Step {
  node: NodeEvent["node"];
  label: string;
  detail?: string;
  tone?: "ok" | "warn";
}

export interface RunView {
  phase: Phase;
  source: "live" | "stored"; // streamed here, or read back from the server
  runId: string | null;
  question: string;
  subquestions: string[];
  steps: Step[];
  result: ResearchResult | null;
  error: string | null; // a failed run or request
  planError: string | null; // the server rejected a plan edit; the run is still paused
  deciding: boolean; // a plan decision was sent and the server hasn't accepted it yet
}

export type Action =
  | { type: "start"; question: string }
  | { type: "continue"; deciding?: boolean } // a plan decision or resume was sent
  | { type: "event"; event: StreamEvent }
  | { type: "failed"; message: string }
  | { type: "planRejected"; message: string }
  | { type: "loaded"; run: RunStatus }
  | { type: "reset" };

export const initialView: RunView = {
  phase: "idle",
  source: "live",
  runId: null,
  question: "",
  subquestions: [],
  steps: [],
  result: null,
  error: null,
  planError: null,
  deciding: false,
};

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

export function describeStep(event: NodeEvent): Step | null {
  switch (event.node) {
    case "planner":
      return { node: "planner", label: `Planned ${plural(event.subquestions.length, "sub-question")}`, detail: event.subquestions.join(" · ") };
    case "review_plan":
      return { node: "review_plan", label: "Plan edited", detail: event.subquestions.join(" · ") };
    case "researcher": {
      const failed = event.sources.length === 0 && event.summary.startsWith("Search failed");
      return {
        node: "researcher",
        label: `Researched “${event.query}”`,
        detail: failed ? event.summary : plural(event.sources.length, "source"),
        tone: failed ? "warn" : undefined,
      };
    }
    case "writer":
      return {
        node: "writer",
        label: event.revision > 1 ? `Rewrote the draft (version ${event.revision})` : "Wrote the first draft",
        detail: plural(event.draft.split(/\s+/).filter(Boolean).length, "word"),
      };
    case "critic":
      if (event.approved) return { node: "critic", label: "Review: approved", tone: "ok" };
      return {
        node: "critic",
        label: "Review: changes requested",
        detail: [event.feedback, event.follow_up_queries?.length ? `searching ${event.follow_up_queries.join(", ")}` : ""]
          .filter(Boolean)
          .join(" — "),
        tone: "warn",
      };
    case "finalize":
      return null; // the report itself shows that the run finished
  }
}

export function runReducer(view: RunView, action: Action): RunView {
  switch (action.type) {
    case "start":
      return { ...initialView, phase: "running", question: action.question };
    case "continue":
      return { ...view, phase: "running", source: "live", error: null, planError: null, deciding: !!action.deciding };
    case "failed":
      return { ...view, phase: "error", error: action.message, deciding: false };
    case "planRejected":
      return { ...view, phase: "awaiting_plan", planError: action.message, deciding: false };
    case "reset":
      return initialView;
    case "loaded": {
      const { run } = action;
      return {
        ...initialView,
        phase: run.status,
        source: "stored",
        runId: run.run_id,
        question: run.question,
        subquestions: run.subquestions,
        result: run.result,
      };
    }
    case "event":
      // Any event after "run" means the server accepted the plan decision.
      return applyEvent(action.event.event === "run" ? view : { ...view, deciding: false }, action.event);
  }
}

function applyEvent(view: RunView, event: StreamEvent): RunView {
  switch (event.event) {
    case "run":
      return { ...view, runId: event.data.run_id };
    case "node": {
      const step = describeStep(event.data);
      const next = step ? { ...view, steps: [...view.steps, step] } : view;
      if (event.data.node === "planner" || event.data.node === "review_plan") {
        return { ...next, subquestions: event.data.subquestions };
      }
      return next;
    }
    case "plan":
      return { ...view, phase: "awaiting_plan", runId: event.data.run_id, subquestions: event.data.subquestions };
    case "done":
      return { ...view, phase: "done", result: event.data, subquestions: event.data.subquestions };
    case "error":
      // The server keeps the checkpoints, so a run that failed part-way can be resumed.
      return { ...view, phase: "error", error: event.data.detail };
  }
}
