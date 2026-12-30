import type { PendingCall } from "../api/types";
import { describePending } from "../lib/chat";

interface Props {
  pending: PendingCall[];
  busy: boolean;
  onDecide: (approved: boolean) => void;
}

export function ConfirmPrompt({ pending, busy, onDecide }: Props) {
  return (
    <section className="confirm" role="group" aria-label="Confirm destructive action">
      <p>The agent wants to:</p>
      <ul>
        {pending.map((call) => (
          <li key={call.id}>{describePending(call)}</li>
        ))}
      </ul>
      <div className="actions">
        <button type="button" className="danger" disabled={busy} onClick={() => onDecide(true)}>
          Approve
        </button>
        <button type="button" disabled={busy} onClick={() => onDecide(false)} autoFocus>
          Reject
        </button>
      </div>
    </section>
  );
}
