import { useCallback, useEffect, useMemo, useState } from "react";
import type { MetricsApi } from "./api/client";
import type { MetricInfo } from "./api/types";
import { Controls, type Selection } from "./components/Controls";
import { KpiCards } from "./components/KpiCards";
import { SeriesChart } from "./components/SeriesChart";
import { useAutoRefresh } from "./hooks/useAutoRefresh";
import { useDimensions } from "./hooks/useDimensions";
import { useMetricData } from "./hooks/useMetricData";
import { findPreset } from "./lib/range";
import { selectionFromSearch, selectionToSearch, updateSelection } from "./lib/selection";

type MetricList = { status: "loading" } | { status: "error"; error: Error } | { status: "ready"; metrics: MetricInfo[] };

interface Props {
  api: MetricsApi;
  now?: () => Date;
}

export function App({ api, now = () => new Date() }: Props) {
  const [list, setList] = useState<MetricList>({ status: "loading" });
  const [listAttempt, setListAttempt] = useState(0);
  const [requested, setRequested] = useState<Selection>(() => selectionFromSearch(window.location.search));
  const [refreshToken, setRefreshToken] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    api
      .listMetrics(controller.signal)
      .then((metrics) => setList({ status: "ready", metrics }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setList({ status: "error", error: error as Error });
      });
    return () => controller.abort();
  }, [api, listAttempt]);

  const metrics = useMemo(() => (list.status === "ready" ? list.metrics : []), [list]);
  // Fall back to the first metric when the URL names none or one that no longer exists.
  const selection = useMemo<Selection>(() => {
    const known = metrics.some((m) => m.name === requested.metric);
    return { ...requested, metric: known ? requested.metric : (metrics[0]?.name ?? "") };
  }, [metrics, requested]);

  useEffect(() => {
    if (list.status !== "ready") return;
    const search = selectionToSearch(selection);
    if (search !== window.location.search) window.history.replaceState(null, "", search);
  }, [list.status, selection]);

  const data = useMetricData(api, selection.metric, selection.range, selection.bucket, refreshToken, now, selection.dims);
  const dimensions = useDimensions(api, selection.metric, selection.range, refreshToken, now);
  const filterLabel = Object.entries(selection.dims)
    .map(([key, value]) => `${key}=${value}`)
    .join(", ");
  // While another metric loads, hide the previous metric's numbers rather than label them with the new name.
  // Stale data for the same metric (range change, refresh) stays visible, dimmed by aria-busy.
  const summary = data.summary?.name === selection.metric ? data.summary : null;
  const series = data.series?.name === selection.metric ? data.series : null;
  const refresh = useCallback(() => setRefreshToken((n) => n + 1), []);
  useAutoRefresh(list.status === "ready" && selection.live && !!selection.metric, data.loading, refresh);
  const onChange = useCallback((change: Partial<Selection>) => setRequested((cur) => updateSelection(cur, change)), []);
  const retryList = () => {
    setList({ status: "loading" });
    setListAttempt((n) => n + 1);
  };

  return (
    <main className="app">
      <header>
        <h1>Metrics dashboard</h1>
        <p className="subtitle">{findPreset(selection.range).label}</p>
      </header>

      {list.status === "loading" && <p className="status">Loading metrics…</p>}
      {list.status === "error" && (
        <div role="alert" className="error">
          <p>Could not load metrics: {list.error.message}</p>
          <button type="button" onClick={retryList}>
            Retry
          </button>
        </div>
      )}
      {list.status === "ready" && metrics.length === 0 && (
        <p className="empty">
          No metrics yet. Send one with <code>POST /events</code>, e.g.{" "}
          <code>{'{"name": "orders", "value": 1}'}</code>.
        </p>
      )}

      {list.status === "ready" && metrics.length > 0 && (
        <>
          <Controls
            metrics={metrics}
            selection={selection}
            onChange={onChange}
            onRefresh={refresh}
            now={now()}
            dimensions={dimensions}
          />
          {data.error && (
            <div role="alert" className="error">
              <p>Could not load {selection.metric}: {data.error.message}</p>
            </div>
          )}
          <KpiCards stats={summary} loading={data.loading} />
          <section className="panel" aria-busy={data.loading}>
            <h2>
              {selection.stat} of <code>{selection.metric}</code> per {selection.bucket}
              {filterLabel && <span className="filter"> where {filterLabel}</span>}
            </h2>
            {series ? (
              <SeriesChart
                points={series.points}
                bucket={series.bucket}
                stat={selection.stat}
                metric={selection.metric}
              />
            ) : (
              !data.error && <p className="status">Loading chart…</p>
            )}
          </section>
        </>
      )}
    </main>
  );
}
