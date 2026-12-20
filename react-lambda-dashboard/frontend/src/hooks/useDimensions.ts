import { useEffect, useState } from "react";
import type { MetricsApi } from "../api/client";
import type { DimensionValues } from "../api/types";
import { findPreset, rangeFor } from "../lib/range";

interface Loaded {
  key: string;
  values: DimensionValues | null;
}

/**
 * Dimension values for the picker. Failures are swallowed on purpose: the
 * dashboard works without a filter, so a broken /dimensions call only hides
 * the picker instead of replacing the chart with an error.
 */
export function useDimensions(
  api: MetricsApi,
  metric: string,
  rangeId: string,
  refreshToken: number,
  now: () => Date = () => new Date(),
): DimensionValues | null {
  const key = `${metric}|${rangeId}|${refreshToken}`;
  const [loaded, setLoaded] = useState<Loaded>({ key: "", values: null });

  useEffect(() => {
    if (!metric) return;
    const controller = new AbortController();
    api
      .dimensions(metric, rangeFor(findPreset(rangeId), now()), controller.signal)
      .then((values) => setLoaded({ key, values }))
      .catch(() => {
        if (!controller.signal.aborted) setLoaded({ key, values: null });
      });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, key, metric, rangeId]);

  // Keep showing the last values for the same metric while a refresh loads, so the picker doesn't flicker.
  return metric && loaded.values?.name === metric ? loaded.values : null;
}
