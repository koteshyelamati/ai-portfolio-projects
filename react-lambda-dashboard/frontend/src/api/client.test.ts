import { describe, expect, it, vi } from "vitest";
import { ApiError, createClient, encodeDimensionFilter } from "./client";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

const range = { from: new Date("2026-12-19T00:00:00Z"), to: new Date("2026-12-19T12:00:00Z") };

describe("createClient", () => {
  it("lists metrics", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ metrics: [{ name: "orders", last_seen: "x" }] }));
    const api = createClient("https://api.example.com/prod/", fetchMock);

    await expect(api.listMetrics()).resolves.toEqual([{ name: "orders", last_seen: "x" }]);
    expect(fetchMock.mock.calls[0]![0]).toBe("https://api.example.com/prod/metrics");
  });

  it("sends the range as ISO timestamps and encodes the metric name", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ points: [] }));
    const api = createClient("http://localhost:3001", fetchMock);

    await api.series("checkout.latency ms", range, "hour");
    const url = new URL(fetchMock.mock.calls[0]![0] as string);
    expect(url.pathname).toBe("/metrics/checkout.latency%20ms/series");
    expect(Object.fromEntries(url.searchParams)).toEqual({
      from: "2026-12-19T00:00:00.000Z",
      to: "2026-12-19T12:00:00.000Z",
      bucket: "hour",
    });
  });

  it("passes the abort signal through", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}));
    const controller = new AbortController();
    await createClient("http://x", fetchMock).summary("orders", range, controller.signal);
    expect(fetchMock.mock.calls[0]![1].signal).toBe(controller.signal);
  });

  it("turns API error bodies into ApiError with field errors", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ error: "invalid bucket", errors: { bucket: "use a larger bucket" } }, 400));
    const error = await createClient("http://x", fetchMock).series("orders", range, "minute").catch((e) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(400);
    expect(error.fieldErrors).toEqual({ bucket: "use a larger bucket" });
    expect(error.message).toBe("invalid bucket — bucket: use a larger bucket");
  });

  it("handles non-JSON error responses", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("<html>Bad Gateway</html>", { status: 502 }));
    const error = await createClient("http://x", fetchMock).listMetrics().catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.message).toBe("request failed with status 502");
  });

  it("sends a dimension filter to summary and series", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () => jsonResponse({}));
    const api = createClient("http://x", fetchMock);
    const filtered = { ...range, dimensions: { tier: "pro", region: "eu-west-1" } };

    await api.summary("orders", filtered);
    await api.series("orders", filtered, "hour");
    for (const [url] of fetchMock.mock.calls) {
      expect(new URL(url as string).searchParams.get("dimension")).toBe("region:eu-west-1,tier:pro");
    }
  });

  it("omits the dimension parameter for an empty filter", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}));
    await createClient("http://x", fetchMock).summary("orders", { ...range, dimensions: {} });
    expect(new URL(fetchMock.mock.calls[0]![0] as string).searchParams.has("dimension")).toBe(false);
  });

  it("loads dimension values without applying the filter", async () => {
    const body = { name: "orders", from: "a", to: "b", dimensions: { region: ["eu-west-1"] }, truncated: [] };
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(body));
    const api = createClient("http://x", fetchMock);

    await expect(api.dimensions("orders", { ...range, dimensions: { region: "eu-west-1" } })).resolves.toEqual(body);
    const url = new URL(fetchMock.mock.calls[0]![0] as string);
    expect(url.pathname).toBe("/metrics/orders/dimensions");
    expect(url.searchParams.has("dimension")).toBe(false);
  });
});

describe("encodeDimensionFilter", () => {
  it("sorts keys and keeps colons in values", () => {
    expect(encodeDimensionFilter({ b: "2", a: "arn:aws:sqs:q" })).toBe("a:arn:aws:sqs:q,b:2");
    expect(encodeDimensionFilter({})).toBe("");
  });
});
