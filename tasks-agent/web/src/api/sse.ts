// Server-Sent Events parser for a fetch() response body.
//
// EventSource only does GET, and every streaming endpoint here is a POST with
// a JSON body, so the stream is read and split by hand (per the WHATWG spec:
// events end at a blank line, "data" lines join with "\n", ":" lines are comments).

export interface RawEvent {
  event: string;
  data: string;
  id?: string;
}

export function* parseBlock(block: string): Generator<RawEvent> {
  let event = "message";
  let id: string | undefined;
  const data: string[] = [];
  for (const line of block.split(/\r\n|\r|\n/)) {
    if (line === "" || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
    else if (field === "id") id = value;
  }
  if (data.length) yield { event, data: data.join("\n"), id };
}

export async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<RawEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder(); // stream mode keeps multi-byte characters split across chunks
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      // A block ends at the first blank line; keep any partial block for the next chunk.
      const parts = buffer.split(/\r\n\r\n|\n\n|\r\r/);
      buffer = parts.pop() ?? "";
      for (const part of parts) yield* parseBlock(part);
    }
    buffer += decoder.decode();
    if (buffer.trim()) yield* parseBlock(buffer); // a final event without its blank line
  } finally {
    reader.releaseLock();
  }
}
