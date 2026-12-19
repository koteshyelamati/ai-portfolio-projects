import { useEffect, useState } from "react";
import type { MetricsApi } from "../api/client";
import type { Bucket, Series, Summary } from "../api/types";
import { findPreset, rangeFor } from "../lib/range";

export interface MetricData {
  loading: boolean;
  summary: Summary | null;
  series: Series | null;
  error: Error | null;
}

interface Loaded {
  key: string;
  summary: Summary | null;
  series: Series | null;
  error: Error | null;
}

/**
 * Fetch summary + series for the selection. `loading` is derived by comparing the
 * request key with the key of the last finished request, so no state is set
 * synchronously inside the effect and stale responses are ignored via abort.
 */
export function useMetricData(
  api: MetricsApi,
  metric: string,
  rangeId: string,
  bucket: Bucket,
  refreshToken: number,
  now: () => Date = () => new Date(),
): MetricData {
  const key = `${metric}|${rangeId}|${bucket}|${refreshToken}`;
  const [loaded, setLoaded] = useState<Loaded>({ key: "", summary: null, series: null, error: null });

  useEffect(() => {
    if (!metric) return;
    const controller = new AbortController();
    const range = rangeFor(findPreset(rangeId), now());
    Promise.all([api.summary(metric, range, controller.signal), api.series(metric, range, bucket, controller.signal)])
      .then(([summary, series]) => setLoaded({ key, summary, series, error: null }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        // Drop the previous metric's numbers so they aren't shown next to this metric's error.
        setLoaded({ key, summary: null, series: null, error: error instanceof Error ? error : new Error(String(error)) });
      });
    return () => controller.abort();
    // `now` is a clock injected for tests; a new function identity must not refetch.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, key, metric, rangeId, bucket]);

  if (!metric) return { loading: false, summary: null, series: null, error: null };
  const current = loaded.key === key;
  return { loading: !current, summary: loaded.summary, series: loaded.series, error: current ? loaded.error : null };
}
