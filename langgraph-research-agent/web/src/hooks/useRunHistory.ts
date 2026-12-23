import { useCallback, useEffect, useState } from "react";
import type { ResearchApi } from "../api/client";
import type { RunSummary } from "../api/types";

const PAGE = 15;

/** Newest-first run history with "load more"; ``refreshKey`` reloads the first page. */
export function useRunHistory(api: ResearchApi, refreshKey: unknown) {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api
      .listRuns(null, PAGE, controller.signal)
      .then((page) => {
        setRuns(page.runs);
        setCursor(page.next_cursor);
        setError(null);
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "Couldn't load runs.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [api, refreshKey]);

  const loadMore = useCallback(async () => {
    if (!cursor) return;
    setLoading(true);
    try {
      const page = await api.listRuns(cursor, PAGE);
      setRuns((prev) => {
        const seen = new Set(prev.map((r) => r.run_id)); // a run updated meanwhile may reappear
        return [...prev, ...page.runs.filter((r) => !seen.has(r.run_id))];
      });
      setCursor(page.next_cursor);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't load runs.");
    } finally {
      setLoading(false);
    }
  }, [api, cursor]);

  const remove = useCallback(
    async (runId: string) => {
      await api.deleteRun(runId);
      setRuns((prev) => prev.filter((r) => r.run_id !== runId));
    },
    [api],
  );

  return { runs, hasMore: cursor !== null, loading, error, loadMore, remove };
}
