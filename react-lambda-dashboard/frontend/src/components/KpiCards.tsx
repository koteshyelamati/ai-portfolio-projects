import type { Stats } from "../api/types";
import { formatValue } from "../lib/format";

const CARDS: { key: keyof Stats; label: string }[] = [
  { key: "count", label: "Events" },
  { key: "sum", label: "Total" },
  { key: "avg", label: "Average" },
  { key: "min", label: "Min" },
  { key: "max", label: "Max" },
];

export function KpiCards({ stats, loading }: { stats: Stats | null; loading: boolean }) {
  return (
    <section className="kpis" aria-label="Summary" aria-busy={loading}>
      {CARDS.map(({ key, label }) => (
        <article className="kpi" key={key}>
          <h3>{label}</h3>
          <p className="kpi-value" data-testid={`kpi-${key}`}>
            {stats ? formatValue(stats[key]) : "—"}
          </p>
        </article>
      ))}
    </section>
  );
}
