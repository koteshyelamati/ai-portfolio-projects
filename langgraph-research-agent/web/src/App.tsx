import { useCallback, useEffect, useState } from "react";
import type { ResearchApi } from "./api/client";
import type { PlanDecision } from "./api/types";
import { PlanReview } from "./components/PlanReview";
import { QuestionForm } from "./components/QuestionForm";
import { Report } from "./components/Report";
import { RunHistory } from "./components/RunHistory";
import { Timeline } from "./components/Timeline";
import { useResearch } from "./hooks/useResearch";
import { useRunHistory } from "./hooks/useRunHistory";

function runIdFromUrl(): string | null {
  return new URLSearchParams(window.location.search).get("run");
}

export function App({ api }: { api: ResearchApi }) {
  const { view, ask, decide, resume, open, reset } = useResearch(api);
  const [historyKey, setHistoryKey] = useState(0);
  const history = useRunHistory(api, historyKey);
  const refreshHistory = useCallback(() => setHistoryKey((k) => k + 1), []);
  const busy = view.phase === "running" && view.source === "live";
  const elsewhere = view.phase === "running" && view.source === "stored";

  // ?run=<id> reopens a run, so a paused or finished run can be bookmarked or shared.
  useEffect(() => {
    const runId = runIdFromUrl();
    if (runId) void open(runId);
  }, [open]);

  useEffect(() => {
    if (runIdFromUrl() === view.runId) return;
    const url = new URL(window.location.href);
    if (view.runId) url.searchParams.set("run", view.runId);
    else url.searchParams.delete("run");
    window.history.replaceState(null, "", url);
  }, [view.runId]);

  const onAsk = (question: string, reviewPlan: boolean) => void ask(question, reviewPlan).then(refreshHistory);
  const onDecide = (decision: PlanDecision) => void decide(decision).then(refreshHistory);
  const onResume = () => void resume().then(refreshHistory);
  const onDelete = async (runId: string) => {
    await history.remove(runId);
    if (runId === view.runId) reset();
  };

  // A run that failed part-way keeps its checkpoints on the server, so it can pick up where it stopped.
  const canResume = view.runId !== null && (view.phase === "interrupted" || view.phase === "error");

  return (
    <div className="app">
      <header>
        <h1>Research agent</h1>
        <p className="muted">Plans sub-questions, researches them in parallel, then writes and reviews a cited report.</p>
      </header>
      <div className="layout">
        <RunHistory
          runs={history.runs}
          selected={view.runId}
          loading={history.loading}
          error={history.error}
          hasMore={history.hasMore}
          onOpen={(runId) => void open(runId)}
          onDelete={onDelete}
          onLoadMore={() => void history.loadMore()}
        />
        <main>
          <QuestionForm busy={busy} onAsk={onAsk} />
          {view.question && view.phase !== "idle" && <h2 className="current">{view.question}</h2>}
          {(view.phase === "error" || view.phase === "interrupted") && (
            <div className="banner" role="alert">
              <span>{view.error ?? "This run stopped before it finished."}</span>
              {canResume && (
                <button type="button" onClick={onResume}>
                  Resume
                </button>
              )}
            </div>
          )}
          {elsewhere && view.runId && (
            <div className="banner">
              <span>This run is in progress in another tab or process.</span>
              <button type="button" className="secondary" onClick={() => view.runId && void open(view.runId)}>
                Refresh
              </button>
            </div>
          )}
          {/* Stays mounted while a decision is in flight, so a rejected edit isn't lost. */}
          {(view.phase === "awaiting_plan" || view.deciding) && (
            <PlanReview
              key={view.runId ?? ""}
              question={view.question}
              subquestions={view.subquestions}
              busy={busy}
              error={view.planError}
              onDecide={onDecide}
            />
          )}
          <Timeline steps={view.steps} live={busy} />
          {view.result && <Report result={view.result} />}
        </main>
      </div>
    </div>
  );
}
