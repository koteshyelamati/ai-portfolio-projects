import type { ToolStep } from "../lib/chat";

function short(value: unknown, limit = 400): string {
  const text = JSON.stringify(value, null, 2) ?? "";
  return text.length > limit ? `${text.slice(0, limit)}…` : text;
}

function isRejected(result: unknown): boolean {
  return typeof result === "object" && result !== null && (result as { error?: unknown }).error === "rejected";
}

interface Props {
  steps: ToolStep[];
  pendingIds?: ReadonlySet<string>; // calls paused for the user's approval
}

function status(step: ToolStep, pendingIds: ReadonlySet<string>) {
  if (step.done) return <pre>{short(step.result)}</pre>;
  if (pendingIds.has(step.id)) return <span className="awaiting">waiting for your approval</span>;
  return <span className="running">running…</span>;
}

export function ToolTrace({ steps, pendingIds = new Set() }: Props) {
  if (!steps.length) return null;
  return (
    <details className="trace" open={steps.some((s) => !s.done)}>
      <summary>
        {steps.length} tool call{steps.length === 1 ? "" : "s"}
      </summary>
      <ol>
        {steps.map((step) => (
          <li key={step.id} className={isRejected(step.result) ? "rejected" : undefined}>
            <code>
              {step.name}({JSON.stringify(step.args)})
            </code>
            {status(step, pendingIds)}
          </li>
        ))}
      </ol>
    </details>
  );
}
