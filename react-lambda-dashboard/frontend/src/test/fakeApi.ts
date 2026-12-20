import { vi } from "vitest";
import { ApiError, type MetricsApi } from "../api/client";
import type { DimensionValues, MetricInfo, Series, Summary } from "../api/types";

export const METRICS: MetricInfo[] = [
  { name: "checkout_latency_ms", last_seen: "2026-12-19T11:50:00Z" },
  { name: "orders", last_seen: "2026-12-19T11:58:00Z" },
];

export function fakeApi(overrides: Partial<MetricsApi> = {}) {
  const api = {
    listMetrics: vi.fn(async () => METRICS),
    summary: vi.fn(
      async (name: string, range: { from: Date; to: Date }): Promise<Summary> => ({
        name,
        from: range.from.toISOString(),
        to: range.to.toISOString(),
        count: name === "orders" ? 12 : 40,
        sum: name === "orders" ? 12 : 8000,
        avg: name === "orders" ? 1 : 200,
        min: 1,
        max: name === "orders" ? 1 : 410,
      }),
    ),
    series: vi.fn(
      async (name: string, range: { from: Date; to: Date }, bucket): Promise<Series> => ({
        name,
        from: range.from.toISOString(),
        to: range.to.toISOString(),
        bucket,
        points: [
          { start: "2026-12-19T10:00:00.000000Z", count: 5, sum: 5, avg: 1, min: 1, max: 1 },
          { start: "2026-12-19T11:00:00.000000Z", count: 7, sum: 7, avg: 1, min: 1, max: 1 },
        ],
      }),
    ),
    dimensions: vi.fn(
      async (name: string, range: { from: Date; to: Date }): Promise<DimensionValues> => ({
        name,
        from: range.from.toISOString(),
        to: range.to.toISOString(),
        dimensions: name === "orders" ? { region: ["eu-west-1", "us-east-1"] } : {},
        truncated: [],
      }),
    ),
  };
  // Overrides replace methods at runtime; callers still see the vi.fn types of the defaults.
  return Object.assign(api, overrides) as typeof api & MetricsApi;
}

export const apiError = (status: number, error: string, errors?: Record<string, string>) =>
  new ApiError(status, { error, errors });
