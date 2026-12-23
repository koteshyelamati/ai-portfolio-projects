import type { ResearchResult, RunStatus, StreamEvent } from "../api/types";
import { paragraphs, segments } from "./citations";
import { describeStep, initialView, runReducer, type Action } from "./run";

const result: ResearchResult = {
  question: "What is RAG?",
  report: "RAG [1]\n\n## Sources\n\n[1] RAG — https://x/rag",
  answer: "RAG [1]",
  subquestions: ["What is RAG?"],
  sources: [{ n: 1, url: "https://x/rag", title: "RAG", cited: true }],
  approved: true,
  revisions: 1,
  reviewer_feedback: "",
};

const play = (actions: Action[]) => actions.reduce(runReducer, initialView);
const ev = (event: StreamEvent): Action => ({ type: "event", event });

describe("segments", () => {
  it("finds citations and bold text", () => {
    expect(segments("**What is RAG?** It retrieves [1][2]. Done.")).toEqual([
      { kind: "bold", text: "What is RAG?" },
      { kind: "text", text: " It retrieves " },
      { kind: "cite", n: 1 },
      { kind: "cite", n: 2 },
      { kind: "text", text: ". Done." },
    ]);
  });

  it("leaves lone asterisks and non-numeric brackets alone", () => {
    expect(segments("a * b [x] ****")).toEqual([{ kind: "text", text: "a * b [x] ****" }]);
  });

  it("splits paragraphs on blank lines", () => {
    expect(paragraphs("one\n\n  \n two \n\n")).toEqual(["one", "two"]);
  });
});

describe("runReducer", () => {
  it("follows a streamed run to its result", () => {
    const view = play([
      { type: "start", question: "What is RAG?" },
      ev({ event: "run", data: { run_id: "r1" } }),
      ev({ event: "node", data: { node: "planner", subquestions: ["a", "b"] } }),
      ev({ event: "node", data: { node: "researcher", query: "a", query_index: 0, sources: [{ url: "u", title: "t" }], summary: "s" } }),
      ev({ event: "node", data: { node: "writer", revision: 1, draft: "one two three" } }),
      ev({ event: "node", data: { node: "critic", approved: true, feedback: "", follow_up_queries: [] } }),
      ev({ event: "node", data: { node: "finalize", report: "r" } }),
      ev({ event: "done", data: result }),
    ]);
    expect(view.phase).toBe("done");
    expect(view.runId).toBe("r1");
    expect(view.result).toBe(result);
    expect(view.steps.map((s) => s.label)).toEqual([
      "Planned 2 sub-questions",
      "Researched “a”",
      "Wrote the first draft",
      "Review: approved",
    ]);
    expect(view.steps[2]?.detail).toBe("3 words");
  });

  it("pauses for plan review, keeps a rejected edit paused, then continues", () => {
    let view = play([
      { type: "start", question: "q?" },
      ev({ event: "plan", data: { run_id: "r1", question: "q?", subquestions: ["a"] } }),
    ]);
    expect(view.phase).toBe("awaiting_plan");
    view = runReducer(view, { type: "continue", deciding: true });
    expect(view.deciding).toBe(true);
    view = runReducer(view, { type: "planRejected", message: "empty plan" });
    expect(view).toMatchObject({ phase: "awaiting_plan", planError: "empty plan", subquestions: ["a"], deciding: false });
    view = runReducer(view, { type: "continue", deciding: true });
    expect(view).toMatchObject({ phase: "running", planError: null });
    view = runReducer(view, ev({ event: "run", data: { run_id: "r1" } }));
    expect(view.deciding).toBe(true); // accepted only once the run actually moves on
    view = runReducer(view, ev({ event: "node", data: { node: "researcher", query: "a", query_index: 0, sources: [], summary: "" } }));
    expect(view.deciding).toBe(false);
  });

  it("keeps the run id when the stream reports an error, so it can be resumed", () => {
    const view = play([
      { type: "start", question: "q?" },
      ev({ event: "run", data: { run_id: "r1" } }),
      ev({ event: "error", data: { detail: "Research failed; see server logs." } }),
    ]);
    expect(view).toMatchObject({ phase: "error", runId: "r1", error: "Research failed; see server logs." });
  });

  it("loads a stored run", () => {
    const run: RunStatus = { run_id: "r9", status: "interrupted", question: "q?", subquestions: ["a"], result: null };
    expect(runReducer(initialView, { type: "loaded", run })).toMatchObject({
      phase: "interrupted",
      source: "stored",
      runId: "r9",
      steps: [],
    });
  });
});

describe("describeStep", () => {
  it("flags failed searches and requested changes", () => {
    expect(describeStep({ node: "researcher", query: "q", query_index: 0, sources: [], summary: "Search failed: HTTP 429" })).toMatchObject({
      tone: "warn",
      detail: "Search failed: HTTP 429",
    });
    expect(describeStep({ node: "critic", approved: false, feedback: "cite more", follow_up_queries: ["x"] })).toMatchObject({
      label: "Review: changes requested",
      detail: "cite more — searching x",
    });
    expect(describeStep({ node: "writer", revision: 2, draft: "a" })?.label).toBe("Rewrote the draft (version 2)");
    expect(describeStep({ node: "finalize", report: "" })).toBeNull();
  });
});
