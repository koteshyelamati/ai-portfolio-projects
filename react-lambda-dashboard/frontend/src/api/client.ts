import type { ApiErrorBody, Bucket, DimensionFilter, DimensionValues, MetricInfo, Series, Summary } from "./types";

export class ApiError extends Error {
  readonly status: number;
  readonly fieldErrors: Record<string, string>;

  constructor(status: number, body: ApiErrorBody | null) {
    const details = body?.errors ? Object.entries(body.errors).map(([k, v]) => `${k}: ${v}`) : [];
    super([body?.error ?? `request failed with status ${status}`, ...details].join(" — "));
    this.name = "ApiError";
    this.status = status;
    this.fieldErrors = body?.errors ?? {};
  }
}

export interface RangeQuery {
  from: Date;
  to: Date;
  /** Only events carrying every pair (summary and series). */
  dimensions?: DimensionFilter;
}

/** `{region: "eu-west-1", tier: "pro"}` -> `region:eu-west-1,tier:pro` (sorted, so URLs are stable). */
export function encodeDimensionFilter(filter: DimensionFilter): string {
  return Object.entries(filter)
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
    .map(([key, value]) => `${key}:${value}`)
    .join(",");
}

export interface MetricsApi {
  listMetrics(signal?: AbortSignal): Promise<MetricInfo[]>;
  summary(name: string, range: RangeQuery, signal?: AbortSignal): Promise<Summary>;
  series(name: string, range: RangeQuery, bucket: Bucket, signal?: AbortSignal): Promise<Series>;
  dimensions(name: string, range: RangeQuery, signal?: AbortSignal): Promise<DimensionValues>;
}

type Fetch = typeof fetch;

export function createClient(baseUrl: string, fetchImpl: Fetch = (...args) => fetch(...args)): MetricsApi {
  const base = baseUrl.replace(/\/+$/, "");

  async function get<T>(path: string, params: Record<string, string>, signal?: AbortSignal): Promise<T> {
    const query = new URLSearchParams(params).toString();
    const response = await fetchImpl(`${base}${path}${query ? `?${query}` : ""}`, {
      headers: { accept: "application/json" },
      signal,
    });
    if (!response.ok) {
      let body: ApiErrorBody | null = null;
      try {
        body = (await response.json()) as ApiErrorBody;
      } catch {
        // non-JSON error (e.g. an API Gateway 502 page) — keep the status only
      }
      throw new ApiError(response.status, body);
    }
    return (await response.json()) as T;
  }

  const rangeParams = ({ from, to }: RangeQuery) => ({ from: from.toISOString(), to: to.toISOString() });
  const filterParams = (range: RangeQuery): Record<string, string> => {
    const encoded = encodeDimensionFilter(range.dimensions ?? {});
    return encoded ? { ...rangeParams(range), dimension: encoded } : rangeParams(range);
  };
  const metricPath = (name: string, leaf: string) => `/metrics/${encodeURIComponent(name)}/${leaf}`;

  return {
    async listMetrics(signal) {
      const body = await get<{ metrics: MetricInfo[] }>("/metrics", {}, signal);
      return body.metrics;
    },
    summary(name, range, signal) {
      return get<Summary>(metricPath(name, "summary"), filterParams(range), signal);
    },
    series(name, range, bucket, signal) {
      return get<Series>(metricPath(name, "series"), { ...filterParams(range), bucket }, signal);
    },
    dimensions(name, range, signal) {
      // Values for the whole range, ignoring any filter, so the picker can switch freely.
      return get<DimensionValues>(metricPath(name, "dimensions"), rangeParams(range), signal);
    },
  };
}

export const apiBaseUrl: string = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:3001";
