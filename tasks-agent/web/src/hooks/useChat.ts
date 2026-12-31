import { useCallback, useEffect, useReducer, useRef } from "react";

import { ApiError, streamChat, streamConfirm } from "../api/client";
import type { ChatEvent } from "../api/types";
import { historyOf, initialState, reducer } from "../lib/chat";

function messageFor(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "The agent is not reachable. Is the API running on port 8000?";
}

export function useChat(fetchImpl: typeof fetch = (...args) => fetch(...args)) {
  const [state, dispatch] = useReducer(reducer, initialState);
  const abort = useRef<AbortController | null>(null);
  const messages = useRef(state.messages);
  messages.current = state.messages;

  useEffect(() => () => abort.current?.abort(), []);

  const consume = useCallback(async (start: (signal: AbortSignal) => AsyncGenerator<ChatEvent>) => {
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    try {
      for await (const event of start(controller.signal)) {
        dispatch({ type: "event", event });
      }
    } catch (error) {
      if (controller.signal.aborted) return;
      dispatch({ type: "failed", message: messageFor(error) });
    }
  }, []);

  const send = useCallback(
    async (text: string) => {
      const history = historyOf(messages.current);
      dispatch({ type: "send", text });
      await consume((signal) => streamChat(text, history, signal, fetchImpl));
    },
    [consume, fetchImpl],
  );

  const decide = useCallback(
    async (approved: boolean) => {
      const threadId = messages.current.at(-1)?.threadId;
      if (!threadId) return;
      dispatch({ type: "confirming" });
      await consume((signal) => streamConfirm(threadId, approved, signal, fetchImpl));
    },
    [consume, fetchImpl],
  );

  return { ...state, send, decide };
}
