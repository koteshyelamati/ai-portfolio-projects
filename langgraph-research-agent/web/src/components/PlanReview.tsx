import { useState, type FormEvent } from "react";
import type { PlanDecision } from "../api/types";

interface Props {
  question: string;
  subquestions: string[];
  busy: boolean;
  error: string | null;
  onDecide: (decision: PlanDecision) => void;
}

const MAX_LENGTH = 300;
const MAX_ITEMS = 8;

export function PlanReview({ question, subquestions, busy, error, onDecide }: Props) {
  const [items, setItems] = useState<string[]>(subquestions);
  const cleaned = items.map((q) => q.trim()).filter(Boolean);
  const changed = cleaned.length !== subquestions.length || cleaned.some((q, i) => q !== subquestions[i]);

  const update = (i: number, value: string) => setItems((prev) => prev.map((q, j) => (j === i ? value : q)));
  const remove = (i: number) => setItems((prev) => prev.filter((_, j) => j !== i));
  const move = (i: number, by: number) =>
    setItems((prev) => {
      const next = [...prev];
      const [item] = next.splice(i, 1);
      next.splice(i + by, 0, item ?? "");
      return next;
    });

  function submit(e: FormEvent) {
    e.preventDefault();
    if (busy || cleaned.length === 0) return;
    onDecide(changed ? { subquestions: cleaned } : { approve: true });
  }

  return (
    <form className="card plan" onSubmit={submit} aria-labelledby="plan-title">
      <h2 id="plan-title">Review the plan</h2>
      <p className="muted">
        The agent will research these sub-questions for “{question}”. Edit, reorder or remove them, or add your own.
      </p>
      <ol>
        {items.map((q, i) => (
          <li key={i}>
            <input
              aria-label={`Sub-question ${i + 1}`}
              value={q}
              maxLength={MAX_LENGTH}
              onChange={(e) => update(i, e.target.value)}
            />
            <button type="button" className="icon" onClick={() => move(i, -1)} disabled={i === 0} aria-label={`Move sub-question ${i + 1} up`}>
              ↑
            </button>
            <button
              type="button"
              className="icon"
              onClick={() => move(i, 1)}
              disabled={i === items.length - 1}
              aria-label={`Move sub-question ${i + 1} down`}
            >
              ↓
            </button>
            <button type="button" className="icon" onClick={() => remove(i)} aria-label={`Remove sub-question ${i + 1}`}>
              ✕
            </button>
          </li>
        ))}
      </ol>
      <button type="button" className="secondary" onClick={() => setItems((prev) => [...prev, ""])} disabled={items.length >= MAX_ITEMS}>
        Add a sub-question
      </button>
      {cleaned.length === 0 && <p className="error-text">Keep at least one sub-question.</p>}
      {error && (
        <p className="error-text" role="alert">
          {error}
        </p>
      )}
      <div className="actions">
        <button type="submit" disabled={busy || cleaned.length === 0}>
          {changed ? "Research the edited plan" : "Approve and research"}
        </button>
      </div>
    </form>
  );
}
