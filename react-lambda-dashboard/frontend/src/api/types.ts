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

export interface TimeRange {
  name: string;
  from: string;
  to: string;
}

export type Summary = TimeRange & Stats;

export interface SeriesPoint extends Stats {
  start: string;
}

export interface Series extends TimeRange {
  bucket: Bucket;
  points: SeriesPoint[];
}

export interface ApiErrorBody {
  error: string;
  errors?: Record<string, string>;
}
