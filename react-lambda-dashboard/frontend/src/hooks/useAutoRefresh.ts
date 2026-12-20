import { useEffect, useRef, useState } from "react";

export const AUTO_REFRESH_MS = 30_000;

/**
 * Call `onTick` every `intervalMs` while `enabled`.
 *
 * - The next tick is scheduled only once the current load has finished
 *   (`busy` false), so a slow API never gets overlapping requests.
 * - Paused while the tab is hidden; on return, refreshes at once if a tick
 *   was missed, otherwise waits out the interval.
 */
export function useAutoRefresh(
  enabled: boolean,
  busy: boolean,
  onTick: () => void,
  intervalMs: number = AUTO_REFRESH_MS,
  doc: Document = document,
): void {
  const [visible, setVisible] = useState(() => doc.visibilityState !== "hidden");
  const hiddenAt = useRef<number | null>(null);
  const tick = useRef(onTick);

  useEffect(() => {
    tick.current = onTick;
  }, [onTick]);

  useEffect(() => {
    const onVisibility = () => {
      const nowVisible = doc.visibilityState !== "hidden";
      if (!nowVisible) {
        hiddenAt.current = Date.now();
      } else if (enabled && hiddenAt.current !== null && Date.now() - hiddenAt.current >= intervalMs) {
        tick.current();
      }
      if (nowVisible) hiddenAt.current = null;
      setVisible(nowVisible);
    };
    doc.addEventListener("visibilitychange", onVisibility);
    return () => doc.removeEventListener("visibilitychange", onVisibility);
  }, [doc, enabled, intervalMs]);

  useEffect(() => {
    if (!enabled || busy || !visible) return;
    const id = setTimeout(() => tick.current(), intervalMs);
    return () => clearTimeout(id);
  }, [enabled, busy, visible, intervalMs]);
}
