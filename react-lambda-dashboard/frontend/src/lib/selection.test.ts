import { describe, expect, it } from "vitest";
import { dimsFromParams, selectionFromSearch, selectionToSearch, updateSelection } from "./selection";

describe("selection", () => {
  it("defaults to 24h, hourly, sum", () => {
    expect(selectionFromSearch("")).toEqual({ metric: "", range: "24h", bucket: "hour", stat: "sum", dims: {}, live: false });
  });

  it("sanitises unknown or invalid values from the URL", () => {
    expect(selectionFromSearch("?range=7d&bucket=minute&stat=median")).toEqual({
      metric: "",
      range: "7d",
      bucket: "hour",
      stat: "sum",
      dims: {},
      live: false,
    });
    expect(selectionFromSearch("?range=forever&bucket=week").range).toBe("24h");
  });

  it("round-trips through the query string", () => {
    const selection = {
      metric: "checkout_latency_ms",
      range: "30d",
      bucket: "day" as const,
      stat: "max" as const,
      dims: { region: "eu-west-1", tier: "pro" },
      live: true,
    };
    expect(selectionFromSearch(selectionToSearch(selection))).toEqual(selection);
  });

  it("re-validates the bucket when the range changes", () => {
    const current = { metric: "orders", range: "1h", bucket: "minute" as const, stat: "sum" as const, dims: {}, live: false };
    expect(updateSelection(current, { range: "30d" }).bucket).toBe("day");
    expect(updateSelection(current, { metric: "x" }).bucket).toBe("minute");
  });

  it("writes the dimension filter as sorted, repeated dim parameters", () => {
    const search = selectionToSearch({ metric: "orders", range: "24h", bucket: "hour", stat: "sum", dims: { tier: "pro", region: "eu-west-1" }, live: false });
    expect(new URLSearchParams(search).getAll("dim")).toEqual(["region:eu-west-1", "tier:pro"]);
  });

  it("clears the filter when the metric changes, keeps it otherwise", () => {
    const current = { metric: "orders", range: "24h", bucket: "hour" as const, stat: "sum" as const, dims: { region: "eu-west-1" }, live: false };
    expect(updateSelection(current, { metric: "latency" }).dims).toEqual({});
    expect(updateSelection(current, { range: "7d" }).dims).toEqual({ region: "eu-west-1" });
    expect(updateSelection(current, { metric: "orders" }).dims).toEqual({ region: "eu-west-1" });
    expect(updateSelection(current, { metric: "latency", dims: { az: "a" } }).dims).toEqual({ az: "a" });
  });
});

describe("live", () => {
  it("is only written to the URL when on", () => {
    const base = { metric: "orders", range: "24h", bucket: "hour" as const, stat: "sum" as const, dims: {} };
    expect(selectionToSearch({ ...base, live: false })).not.toContain("live");
    expect(selectionToSearch({ ...base, live: true })).toContain("live=1");
    expect(selectionFromSearch("?live=yes").live).toBe(false);
  });
});

describe("dimsFromParams", () => {
  const parse = (search: string) => dimsFromParams(new URLSearchParams(search));

  it("keeps colons in values", () => {
    expect(parse("?dim=arn:arn:aws:sqs:q")).toEqual({ arn: "arn:aws:sqs:q" });
  });

  it("drops malformed, duplicate and comma-containing pairs", () => {
    expect(parse("?dim=region&dim=:x&dim=re.gion:x&dim=a:1&dim=a:2&dim=b:x,y")).toEqual({ a: "1" });
  });

  it("stops at the API's filter limit", () => {
    const search = "?" + Array.from({ length: 7 }, (_, i) => `dim=k${i}:v`).join("&");
    expect(Object.keys(parse(search))).toHaveLength(5);
  });
});
