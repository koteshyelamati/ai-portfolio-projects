import { useState, type FormEvent } from "react";

interface Props {
  busy: boolean;
  onAsk: (question: string, reviewPlan: boolean) => void;
}

export function QuestionForm({ busy, onAsk }: Props) {
  const [question, setQuestion] = useState("");
  const [reviewPlan, setReviewPlan] = useState(false);
  const trimmed = question.trim();
  const tooShort = trimmed.length < 3;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!tooShort && !busy) onAsk(trimmed, reviewPlan);
  }

  return (
    <form className="ask" onSubmit={submit}>
      <label htmlFor="question">Question</label>
      <div className="ask-row">
        <input
          id="question"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          maxLength={500}
          placeholder="How does LangGraph checkpointing work?"
          autoComplete="off"
        />
        <button type="submit" disabled={busy || tooShort}>
          {busy ? "Researching…" : "Research"}
        </button>
      </div>
      <label className="check">
        <input type="checkbox" checked={reviewPlan} onChange={(e) => setReviewPlan(e.target.checked)} />
        Let me review the plan before researching
      </label>
    </form>
  );
}
