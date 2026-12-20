import type { Bucket, DimensionFilter, DimensionValues, MetricInfo } from "../api/types";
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
  /** Auto-refresh every 30 s (`?live=1`), e.g. for a wall display. */
  live: boolean;
}

interface Props {
  metrics: MetricInfo[];
  selection: Selection;
  onChange: (next: Partial<Selection>) => void;
  onRefresh: () => void;
  now: Date;
  dimensions?: DimensionValues | null;
}

/** Options for one key; a value from the URL that wasn't seen in this range stays selectable. */
function optionsFor(values: string[], selected: string | undefined): string[] {
  return selected && !values.includes(selected) ? [selected, ...values] : values;
}

const STATS: ChartStat[] = ["sum", "avg", "max", "min", "count"];

export function Controls({ metrics, selection, onChange, onRefresh, now, dimensions }: Props) {
  const preset = findPreset(selection.range);
  const current = metrics.find((m) => m.name === selection.metric);
  const dimensionKeys = [
    ...new Set([...Object.keys(dimensions?.dimensions ?? {}), ...Object.keys(selection.dims)]),
  ].sort();
  const setDimension = (key: string, value: string) => {
    const dims = { ...selection.dims };
    if (value) dims[key] = value;
    else delete dims[key];
    onChange({ dims });
  };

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
      {dimensionKeys.map((key) => (
        <label key={key} className="dimension">
          {key}
          <select value={selection.dims[key] ?? ""} onChange={(e) => setDimension(key, e.target.value)}>
            <option value="">All</option>
            {optionsFor(dimensions?.dimensions[key] ?? [], selection.dims[key]).map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
          {dimensions?.truncated.includes(key) && <small>first 100 shown</small>}
        </label>
      ))}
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
      <label className="radio">
        <input type="checkbox" checked={selection.live} onChange={(e) => onChange({ live: e.target.checked })} />
        Auto-refresh (30s)
      </label>
      {current && <p className="last-seen">Last event {formatRelative(current.last_seen, now)}</p>}
    </form>
  );
}
