import type { Bucket, SeriesPoint, Stats } from "../api/types";
import { formatBucketLabel, formatValue } from "../lib/format";

export type ChartStat = keyof Stats;

const WIDTH = 720;
const HEIGHT = 260;
const PAD = { top: 12, right: 12, bottom: 28, left: 56 };

export interface ChartGeometry {
  bars: { x: number; y: number; width: number; height: number; point: SeriesPoint; value: number | null }[];
  ticks: { y: number; value: number }[];
  max: number;
}

/** Pure layout so the scaling is unit-tested without rendering. */
export function layoutChart(points: SeriesPoint[], stat: ChartStat): ChartGeometry {
  const values = points.map((p) => p[stat]);
  const max = Math.max(0, ...values.filter((v): v is number => v !== null));
  const min = Math.min(0, ...values.filter((v): v is number => v !== null));
  const span = max - min || 1;
  const plotW = WIDTH - PAD.left - PAD.right;
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const slot = points.length ? plotW / points.length : plotW;
  const barW = Math.max(1, slot * 0.8);
  const yOf = (v: number) => PAD.top + plotH - ((v - min) / span) * plotH;

  const bars = points.map((point, i) => {
    const value = point[stat];
    const top = value === null ? yOf(0) : Math.min(yOf(value), yOf(0));
    const height = value === null ? 0 : Math.abs(yOf(value) - yOf(0));
    return { x: PAD.left + i * slot + (slot - barW) / 2, y: top, width: barW, height, point, value };
  });
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => ({ value: min + f * span, y: yOf(min + f * span) }));
  return { bars, ticks, max };
}

interface Props {
  points: SeriesPoint[];
  bucket: Bucket;
  stat: ChartStat;
  metric: string;
}

export function SeriesChart({ points, bucket, stat, metric }: Props) {
  if (points.every((p) => p.count === 0)) {
    return <p className="empty">No events for {metric} in this range.</p>;
  }
  const { bars, ticks } = layoutChart(points, stat);
  const labelEvery = Math.max(1, Math.ceil(points.length / 8));

  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={`${stat} of ${metric} per ${bucket}`}>
        {ticks.map((t) => (
          <g key={t.y} className="tick">
            <line x1={PAD.left} x2={WIDTH - PAD.right} y1={t.y} y2={t.y} />
            <text x={PAD.left - 8} y={t.y} dy="0.32em" textAnchor="end">
              {formatValue(t.value)}
            </text>
          </g>
        ))}
        {bars.map((b, i) => (
          <g key={b.point.start}>
            {b.value !== null && (
              <rect className="bar" x={b.x} y={b.y} width={b.width} height={Math.max(b.height, 1)}>
                <title>{`${formatBucketLabel(b.point.start, bucket)}: ${formatValue(b.value)} (${b.point.count} events)`}</title>
              </rect>
            )}
            {i % labelEvery === 0 && (
              <text className="x-label" x={b.x + b.width / 2} y={HEIGHT - 8} textAnchor="middle">
                {formatBucketLabel(b.point.start, bucket)}
              </text>
            )}
          </g>
        ))}
      </svg>
      <details>
        <summary>Show data table</summary>
        <table>
          <thead>
            <tr>
              <th scope="col">Bucket</th>
              <th scope="col">Events</th>
              <th scope="col">{stat}</th>
            </tr>
          </thead>
          <tbody>
            {points.map((p) => (
              <tr key={p.start}>
                <td>{formatBucketLabel(p.start, bucket)}</td>
                <td>{p.count}</td>
                <td>{formatValue(p[stat])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
