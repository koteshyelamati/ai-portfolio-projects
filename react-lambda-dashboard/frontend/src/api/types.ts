// Response shapes of the metrics API (react-lambda-dashboard/backend).

export type Bucket = "minute" | "hour" | "day";

export interface MetricInfo {
  name: string;
  last_seen: string;
}

export interface Stats {
  count: number;
  sum: number;
  avg: number | null;
  min: number | null;
  max: number | null;
}

/** Dimension filter: every pair must match (`region: "eu-west-1"`). */
export type DimensionFilter = Record<string, string>;

export interface TimeRange {
  name: string;
  from: string;
  to: string;
  /** Echo of the filter the API applied; absent when unfiltered. */
  dimensions?: DimensionFilter;
}

export type Summary = TimeRange & Stats;

export interface SeriesPoint extends Stats {
  start: string;
}

export interface Series extends TimeRange {
  bucket: Bucket;
  points: SeriesPoint[];
}

export interface DimensionValues {
  name: string;
  from: string;
  to: string;
  dimensions: Record<string, string[]>;
  /** Keys with more values than the API returns. */
  truncated: string[];
}

export interface ApiErrorBody {
  error: string;
  errors?: Record<string, string>;
}
