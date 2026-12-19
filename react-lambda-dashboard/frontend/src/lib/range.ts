import type { Bucket } from "../api/types";

export const BUCKET_MS: Record<Bucket, number> = {
  minute: 60_000,
  hour: 3_600_000,
  day: 86_400_000,
};

// Must match MAX_POINTS in backend/src/metrics_api/aggregation.py.
export const MAX_POINTS = 2000;

export interface RangePreset {
  id: string;
  label: string;
  durationMs: number;
  defaultBucket: Bucket;
}

export const PRESETS: readonly RangePreset[] = [
  { id: "1h", label: "Last hour", durationMs: BUCKET_MS.hour, defaultBucket: "minute" },
  { id: "24h", label: "Last 24 hours", durationMs: BUCKET_MS.day, defaultBucket: "hour" },
  { id: "7d", label: "Last 7 days", durationMs: 7 * BUCKET_MS.day, defaultBucket: "hour" },
  { id: "30d", label: "Last 30 days", durationMs: 30 * BUCKET_MS.day, defaultBucket: "day" },
];

export function findPreset(id: string): RangePreset {
  return PRESETS.find((p) => p.id === id) ?? PRESETS[1]!;
}

export function rangeFor(preset: RangePreset, now: Date): { from: Date; to: Date } {
  return { from: new Date(now.getTime() - preset.durationMs), to: now };
}

/** Buckets the API will accept for this preset (it rejects ranges over MAX_POINTS buckets). */
export function allowedBuckets(preset: RangePreset): Bucket[] {
  return (Object.keys(BUCKET_MS) as Bucket[]).filter(
    (b) => Math.floor(preset.durationMs / BUCKET_MS[b]) + 1 <= MAX_POINTS && preset.durationMs >= BUCKET_MS[b],
  );
}

/** Keep the chosen bucket if still valid for a new preset, else fall back to its default. */
export function bucketForPreset(preset: RangePreset, current: Bucket): Bucket {
  return allowedBuckets(preset).includes(current) ? current : preset.defaultBucket;
}
