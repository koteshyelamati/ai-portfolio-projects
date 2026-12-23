import { useCallback, useEffect, useReducer, useRef } from "react";
import { ApiError, type ResearchApi } from "../api/client";
import type { PlanDecision, StreamEvent } from "../api/types";
import { initialView, runReducer } from "../lib/run";

const message = (err: unknown) => (err instanceof Error ? err.message : "Something went wrong.");
const isAbort = (err: unknown) => err instanceof DOMException && err.name === "AbortError";

/** Drive one run at a time: start, review its plan, resume or open a stored one. */
export function useResearch(api: ResearchApi) {
  const [view, dispatch] = useReducer(runReducer, initialView);
  const current = useRef<AbortController | null>(null);

  // A new action cancels whatever the previous one was still reading.
  const begin = useCallback(() => {
    current.current?.abort();
    const controller = new AbortController();
    current.current = controller;
    return controller;
  }, []);

  useEffect(() => () => current.current?.abort(), []);

  const consume = useCallback(
    async (events: AsyncGenerator<StreamEvent>, controller: AbortController, onRejected?: (err: ApiError) => boolean) => {
      let finished = false;
      try {
        for await (const event of events) {
          if (controller.signal.aborted) return;
          dispatch({ type: "event", event });
          if (event.event === "done" || event.event === "plan" || event.event === "error") finished = true;
        }
        if (!finished && !controller.signal.aborted) {
          dispatch({ type: "failed", message: "The connection closed before the run finished." });
        }
      } catch (err) {
        if (isAbort(err) || controller.signal.aborted) return;
        if (err instanceof ApiError && onRejected?.(err)) return;
        dispatch({ type: "failed", message: message(err) });
      }
    },
    [],
  );

  const ask = useCallback(
    (question: string, reviewPlan: boolean) => {
      const controller = begin();
      dispatch({ type: "start", question });
      return consume(api.streamResearch(question, reviewPlan, controller.signal), controller);
    },
    [api, begin, consume],
  );

  const decide = useCallback(
    (decision: PlanDecision) => {
      if (!view.runId) return Promise.resolve();
      const controller = begin();
      dispatch({ type: "continue", deciding: true });
      // 422: the edit was invalid and the run is still waiting for a plan.
      return consume(api.streamPlan(view.runId, decision, controller.signal), controller, (err) => {
        if (err.status !== 422) return false;
        dispatch({ type: "planRejected", message: err.message });
        return true;
      });
    },
    [api, begin, consume, view.runId],
  );

  const resume = useCallback(() => {
    if (!view.runId) return Promise.resolve();
    const controller = begin();
    dispatch({ type: "continue" });
    return consume(api.streamResume(view.runId, controller.signal), controller);
  }, [api, begin, consume, view.runId]);

  const open = useCallback(
    async (runId: string) => {
      const controller = begin();
      try {
        const run = await api.getRun(runId, controller.signal);
        if (!controller.signal.aborted) dispatch({ type: "loaded", run });
      } catch (err) {
        if (isAbort(err) || controller.signal.aborted) return;
        dispatch({ type: "reset" });
        dispatch({ type: "failed", message: err instanceof ApiError && err.status === 404 ? "That run no longer exists." : message(err) });
      }
    },
    [api, begin],
  );

  const reset = useCallback(() => {
    current.current?.abort();
    dispatch({ type: "reset" });
  }, []);

  return { view, ask, decide, resume, open, reset };
}
