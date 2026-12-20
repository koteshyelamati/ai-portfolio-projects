import type { Bucket, DimensionFilter, MetricInfo } from "../api/types";
import { formatRelative } from "../lib/format";
import { allowedBuckets, findPreset, PRESETS } from "../lib/range";
import type { ChartStat } from "./SeriesChart";

export interface Selection {
  metric: string;
  range: string;
  bucket: Bucket;
  stat: ChartStat;
  /** Dimension filter, e.g. `{region: "eu-west-1"}`; empty for all events. */
  dims: DimensionFilter;
}

interface Props {
  metrics: MetricInfo[];
  selection: Selection;
  onChange: (next: Partial<Selection>) => void;
  onRefresh: () => void;
  now: Date;
}

const STATS: ChartStat[] = ["sum", "avg", "max", "min", "count"];

export function Controls({ metrics, selection, onChange, onRefresh, now }: Props) {
  const preset = findPreset(selection.range);
  const current = metrics.find((m) => m.name === selection.metric);

  return (
    <form className="controls" onSubmit={(e) => e.preventDefault()}>
      <label>
        Metric
        <select value={selection.metric} onChange={(e) => onChange({ metric: e.target.value })}>
          {metrics.map((m) => (
            <option key={m.name} value={m.name}>
              {m.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Range
        <select value={preset.id} onChange={(e) => onChange({ range: e.target.value })}>
          {PRESETS.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </select>
      </label>
      <fieldset>
        <legend>Bucket</legend>
        {allowedBuckets(preset).map((b) => (
          <label key={b} className="radio">
            <input
              type="radio"
              name="bucket"
              value={b}
              checked={selection.bucket === b}
              onChange={() => onChange({ bucket: b })}
            />
            {b}
          </label>
        ))}
      </fieldset>
      <label>
        Chart
        <select value={selection.stat} onChange={(e) => onChange({ stat: e.target.value as ChartStat })}>
          {STATS.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
      </label>
      <button type="button" onClick={onRefresh}>
        Refresh
      </button>
      {current && <p className="last-seen">Last event {formatRelative(current.last_seen, now)}</p>}
    </form>
  );
}
