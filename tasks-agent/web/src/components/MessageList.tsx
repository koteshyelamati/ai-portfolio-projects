import type { Message } from "../lib/chat";
import { ToolTrace } from "./ToolTrace";

export function MessageList({ messages }: { messages: Message[] }) {
  if (!messages.length) {
    return <p className="empty">Ask about your task board: list, create, start, close or delete tasks.</p>;
  }
  return (
    <ol className="messages" aria-live="polite">
      {messages.map((m) => (
        <li key={m.id} className={`message ${m.role} ${m.status}`}>
          <span className="who">{m.role === "user" ? "You" : "Agent"}</span>
          {m.role === "assistant" && <ToolTrace steps={m.steps} pendingIds={new Set(m.pending.map((c) => c.id))} />}
          <div className="text">
            {m.text || (m.status === "streaming" ? <span className="running">thinking…</span> : null)}
          </div>
        </li>
      ))}
    </ol>
  );
}
