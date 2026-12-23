import { ApiError, createClient, errorMessage } from "./client";

function sseResponse(text: string): Response {
  return new Response(text, { status: 200, headers: { "content-type": "text/event-stream" } });
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

async function collect<T>(gen: AsyncGenerator<T>): Promise<T[]> {
  const out: T[] = [];
  for await (const item of gen) out.push(item);
  return out;
}

describe("errorMessage", () => {
  it("uses a string detail", () => {
    expect(errorMessage(409, { detail: "run is done" })).toBe("run is done");
  });

  it("joins validation errors with their field", () => {
    const body = { detail: [{ loc: ["body", "question"], msg: "String should have at least 3 characters" }] };
    expect(errorMessage(422, body)).toBe("question: String should have at least 3 characters");
  });

  it("falls back to the status", () => {
    expect(errorMessage(502, null)).toBe("Request failed (HTTP 502).");
  });
});

describe("createClient", () => {
  it("posts the question and yields typed events, skipping unknown ones", async () => {
    const fetchImpl = vi.fn<typeof fetch>(async () =>
      sseResponse('event: run\ndata: {"run_id":"r1"}\n\nevent: ping\ndata: {}\n\nevent: node\ndata: {"node":"planner","subquestions":["a"]}\n\n'),
    );
    const api = createClient("http://api/", fetchImpl);
    const events = await collect(api.streamResearch("What is RAG?", true));
    expect(events).toEqual([
      { event: "run", data: { run_id: "r1" } },
      { event: "node", data: { node: "planner", subquestions: ["a"] } },
    ]);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://api/research/stream");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ question: "What is RAG?", review_plan: true });
  });

  it("throws ApiError with the server's detail before a stream starts", async () => {
    const api = createClient("", async () => jsonResponse({ detail: "plan must have at least one sub-question" }, 422));
    const gen = api.streamPlan("r1", { subquestions: [] });
    await expect(gen.next()).rejects.toEqual(new ApiError(422, "plan must have at least one sub-question"));
  });

  it("pages run history with limit and cursor", async () => {
    const fetchImpl = vi.fn<typeof fetch>(async () => jsonResponse({ runs: [], next_cursor: null }));
    const api = createClient("", fetchImpl);
    await api.listRuns("1f0-abc", 5);
    expect(fetchImpl.mock.calls[0]?.[0]).toBe("/research?limit=5&cursor=1f0-abc");
    await api.listRuns();
    expect(fetchImpl.mock.calls[1]?.[0]).toBe("/research?limit=20");
  });

  it("escapes run ids and reports failed deletes", async () => {
    const fetchImpl = vi.fn<typeof fetch>(async () => jsonResponse({ detail: "Unknown run id." }, 404));
    const api = createClient("", fetchImpl);
    await expect(api.deleteRun("a/b")).rejects.toMatchObject({ status: 404, message: "Unknown run id." });
    expect(fetchImpl.mock.calls[0]?.[0]).toBe("/research/a%2Fb");
  });

  it("resumes over the resume stream endpoint without a body", async () => {
    const fetchImpl = vi.fn<typeof fetch>(async () => sseResponse("event: done\ndata: {}\n\n"));
    await collect(createClient("", fetchImpl).streamResume("r1"));
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/research/r1/resume/stream");
    expect(init.body).toBeUndefined();
  });
});
