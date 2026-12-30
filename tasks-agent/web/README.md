# tasks-agent web panel

React 19 + Vite chat panel for the [tasks-agent](../) API. It streams the reply from
`POST /chat/stream`, shows each tool call with its result, and asks you to approve or reject a
delete before the agent runs it.

```bash
# API with the in-memory demo board (from tasks-agent/)
TASKS_AGENT_FAKE=1 uvicorn tasks_agent.api:app --port 8000

# Panel on http://localhost:5175 (proxies /chat to API_URL, default http://127.0.0.1:8000)
npm ci
npm run dev
```

| Path | What it does |
|---|---|
| `src/api/sse.ts` | Reads server-sent events from a `fetch` body (EventSource cannot POST) |
| `src/api/client.ts` | `streamChat()` yields typed events; `confirm()` posts the decision |
| `src/lib/chat.ts` | Pure reducer: events → messages, trace, pending calls; history for the next request |
| `src/hooks/useChat.ts` | Wires the reducer to the client, aborts a stream on unmount |
| `src/components/` | Message list, tool trace, confirm prompt, composer (Enter sends, Shift+Enter new line) |

```bash
npm run lint && npm run typecheck && npm test && npm run build
```

30 tests (Vitest + Testing Library): the SSE reader, the client, the reducer, the components,
and the full send → trace → approve / reject flow against a fake API (`src/test/fakeApi.ts`).
