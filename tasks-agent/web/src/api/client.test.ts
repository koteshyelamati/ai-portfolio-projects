import { ApiError, confirm, streamChat, streamConfirm } from "./client";

function sseResponse(text: string, status = 200): Response {
  return new Response(text, { status, headers: { "Content-Type": "text/event-stream" } });
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

async function collect<T>(gen: AsyncGenerator<T>): Promise<T[]> {
  const out: T[] = [];
  for await (const item of gen) out.push(item);
  return out;
}

describe("streamChat", () => {
  it("posts the message and history and yields typed events", async () => {
    const fetchImpl = vi.fn(async () =>
      sseResponse(
        'event: tool_call\ndata: {"id":"c1","name":"list_tasks","args":{}}\n\n' +
          'event: token\ndata: {"text":"Hi"}\n\n' +
          'event: done\ndata: {"thread_id":"t1","reply":"Hi","stopped":false}\n\n',
      ),
    );
    const history = [{ role: "user" as const, content: "earlier" }];
    const events = await collect(streamChat("show my tasks", history, undefined, fetchImpl));

    expect(events).toEqual([
      { type: "tool_call", id: "c1", name: "list_tasks", args: {} },
      { type: "token", text: "Hi" },
      { type: "done", thread_id: "t1", reply: "Hi", stopped: false },
    ]);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/chat/stream");
    expect(JSON.parse(init.body as string)).toEqual({ message: "show my tasks", history });
  });

  it("skips events it does not know", async () => {
    const fetchImpl = async () => sseResponse('event: ping\ndata: {}\n\nevent: token\ndata: {"text":"a"}\n\n');
    expect(await collect(streamChat("x", [], undefined, fetchImpl))).toEqual([{ type: "token", text: "a" }]);
  });

  it("turns a validation error into an ApiError", async () => {
    const fetchImpl = async () => jsonResponse({ detail: [{ msg: "too long" }] }, 422);
    await expect(collect(streamChat("x", [], undefined, fetchImpl))).rejects.toMatchObject({
      name: "ApiError",
      status: 422,
      message: "The request was not valid",
    });
  });
});

describe("streamConfirm", () => {
  it("posts the decision to the thread's stream endpoint and yields its events", async () => {
    const fetchImpl = vi.fn(async () =>
      sseResponse(
        'event: tool_result\ndata: {"id":"d","name":"delete_task","result":{"deleted":4}}\n\n' +
          'event: done\ndata: {"thread_id":"t/1","reply":"Deleted task #4.","stopped":false}\n\n',
      ),
    );
    const events = await collect(streamConfirm("t/1", true, undefined, fetchImpl));
    expect(events.map((e) => e.type)).toEqual(["tool_result", "done"]);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/chat/t%2F1/confirm/stream");
    expect(JSON.parse(init.body as string)).toEqual({ approved: true });
  });

  it("reports a thread with nothing waiting", async () => {
    const fetchImpl = async () => jsonResponse({ detail: "Nothing is waiting for confirmation in this thread" }, 404);
    await expect(collect(streamConfirm("gone", false, undefined, fetchImpl))).rejects.toMatchObject({ status: 404 });
  });
});

describe("confirm", () => {
  it("posts the decision to the thread", async () => {
    const reply = { reply: "Deleted task #4.", tool_calls: [], stopped: false, thread_id: "t/1", pending: [] };
    const fetchImpl = vi.fn(async () => jsonResponse(reply));
    expect(await confirm("t/1", true, fetchImpl)).toEqual(reply);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/chat/t%2F1/confirm");
    expect(JSON.parse(init.body as string)).toEqual({ approved: true });
  });

  it("uses the API's detail for a missing thread", async () => {
    const fetchImpl = async () => jsonResponse({ detail: "Nothing is waiting for confirmation in this thread" }, 404);
    const error = await confirm("gone", false, fetchImpl).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).message).toBe("Nothing is waiting for confirmation in this thread");
  });
});
