import { useState } from "react";
import type { RunState, RunSummary } from "../api/types";

const STATUS_LABEL: Record<RunState, string> = {
  awaiting_plan: "needs review",
  running: "running",
  interrupted: "stopped",
  done: "done",
};

interface Props {
  runs: RunSummary[];
  selected: string | null;
  loading: boolean;
  error: string | null;
  hasMore: boolean;
  onOpen: (runId: string) => void;
  onDelete: (runId: string) => Promise<void>;
  onLoadMore: () => void;
}

function when(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function RunHistory({ runs, selected, loading, error, hasMore, onOpen, onDelete, onLoadMore }: Props) {
  const [confirming, setConfirming] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  async function confirmDelete(runId: string) {
    setConfirming(null);
    try {
      await onDelete(runId);
      setDeleteError(null);
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : "Couldn't delete the run.");
    }
  }

  return (
    <nav className="history" aria-labelledby="history-title">
      <h2 id="history-title">Past runs</h2>
      {error && <p className="error-text">{error}</p>}
      {deleteError && (
        <p className="error-text" role="alert">
          {deleteError}
        </p>
      )}
      {!loading && !error && runs.length === 0 && <p className="muted">No runs yet.</p>}
      <ul>
        {runs.map((r) => (
          <li key={r.run_id} className={r.run_id === selected ? "selected" : undefined}>
            <button
              type="button"
              className="run"
              title={r.question}
              onClick={() => onOpen(r.run_id)}
              aria-current={r.run_id === selected || undefined}
            >
              <span className="q">{r.question}</span>
              <span className="sub">
                <span className={`status status-${r.status}`}>{STATUS_LABEL[r.status]}</span> {when(r.updated_at)}
              </span>
            </button>
            {confirming === r.run_id ? (
              <button type="button" className="icon danger" onClick={() => confirmDelete(r.run_id)} aria-label={`Confirm deleting “${r.question}”`}>
                Delete?
              </button>
            ) : (
              <button
                type="button"
                className="icon"
                onClick={() => setConfirming(r.run_id)}
                disabled={r.status === "running"}
                aria-label={`Delete “${r.question}”`}
              >
                ✕
              </button>
            )}
          </li>
        ))}
      </ul>
      {hasMore && (
        <button type="button" className="secondary" onClick={onLoadMore} disabled={loading}>
          {loading ? "Loading…" : "Load more"}
        </button>
      )}
    </nav>
  );
}
