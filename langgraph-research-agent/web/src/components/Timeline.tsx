import type { Step } from "../lib/run";

export function Timeline({ steps, live }: { steps: Step[]; live: boolean }) {
  if (!steps.length && !live) return null;
  return (
    <section className="card" aria-labelledby="progress-title">
      <h2 id="progress-title">Progress</h2>
      <ol className="timeline" aria-live="polite">
        {steps.map((step, i) => (
          <li key={i} className={step.tone ? `tone-${step.tone}` : undefined}>
            <span className="node">{step.node.replace("_", " ")}</span>
            <span className="label">{step.label}</span>
            {step.detail && <span className="detail">{step.detail}</span>}
          </li>
        ))}
        {live && <li className="pending">Working…</li>}
      </ol>
    </section>
  );
}
