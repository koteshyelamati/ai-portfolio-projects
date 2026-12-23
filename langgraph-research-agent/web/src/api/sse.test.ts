import { parseBlock, readEvents } from "./sse";

function streamOf(...chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

async function collect(body: ReadableStream<Uint8Array>) {
  const out = [];
  for await (const e of readEvents(body)) out.push(e);
  return out;
}

describe("parseBlock", () => {
  it("reads event, id and data fields", () => {
    expect([...parseBlock('event: node\nid: 3\ndata: {"a":1}')]).toEqual([
      { event: "node", id: "3", data: '{"a":1}' },
    ]);
  });

  it("joins data lines, skips comments and defaults to message", () => {
    expect([...parseBlock(": keep-alive\ndata: a\ndata:b")]).toEqual([{ event: "message", data: "a\nb", id: undefined }]);
  });

  it("ignores blocks without data", () => {
    expect([...parseBlock("event: ping")]).toEqual([]);
  });
});

describe("readEvents", () => {
  it("handles events split across chunks", async () => {
    const events = await collect(streamOf("event: run\nda", 'ta: {"run_id":"x"}\n', "\nevent: done\ndata: {}\n\n"));
    expect(events.map((e) => [e.event, e.data])).toEqual([
      ["run", '{"run_id":"x"}'],
      ["done", "{}"],
    ]);
  });

  it("accepts CRLF line endings and a last event without a blank line", async () => {
    const events = await collect(streamOf("event: a\r\ndata: 1\r\n\r\nevent: b\r\ndata: 2"));
    expect(events.map((e) => e.event)).toEqual(["a", "b"]);
  });

  it("decodes multi-byte characters split between chunks", async () => {
    const bytes = new TextEncoder().encode("data: café\n\n");
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(bytes.slice(0, 9)); // splits the two bytes of "é"
        controller.enqueue(bytes.slice(9));
        controller.close();
      },
    });
    expect((await collect(body))[0]?.data).toBe("café");
  });
});
