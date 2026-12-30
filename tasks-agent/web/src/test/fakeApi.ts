// A fetch stand-in for the agent API: queue SSE bodies for /chat/stream and JSON for confirm.

type Reply = { status?: number; body: string; type: string };

export function sse(...events: [string, unknown][]): Reply {
  return {
    type: "text/event-stream",
    body: events.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join(""),
  };
}

export function json(data: unknown, status = 200): Reply {
  return { type: "application/json", body: JSON.stringify(data), status };
}

export function fakeApi(...replies: Reply[]) {
  const calls: { url: string; body: unknown }[] = [];
  const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(input), body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const reply = replies.shift();
    if (!reply) throw new TypeError("Failed to fetch");
    return new Response(reply.body, { status: reply.status ?? 200, headers: { "Content-Type": reply.type } });
  }) as typeof fetch;
  return { fetchImpl, calls };
}
