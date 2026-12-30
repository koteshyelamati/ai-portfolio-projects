import { Composer } from "./components/Composer";
import { ConfirmPrompt } from "./components/ConfirmPrompt";
import { MessageList } from "./components/MessageList";
import { useChat } from "./hooks/useChat";

export default function App({ fetchImpl }: { fetchImpl?: typeof fetch }) {
  const { messages, busy, send, decide } = useChat(fetchImpl);
  const last = messages.at(-1);
  const waiting = last?.status === "waiting" && last.pending.length > 0;

  return (
    <main className="app">
      <header>
        <h1>Tasks agent</h1>
        <p>A LangGraph agent over the task board. Deletes wait for your approval.</p>
      </header>
      <MessageList messages={messages} />
      {waiting && <ConfirmPrompt pending={last.pending} busy={busy} onDecide={decide} />}
      <Composer disabled={busy || waiting} onSend={send} />
    </main>
  );
}
