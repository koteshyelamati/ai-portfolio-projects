import { describe, expect, it } from "vitest";
import { selectionFromSearch, selectionToSearch, updateSelection } from "./selection";

describe("selection", () => {
  it("defaults to 24h, hourly, sum", () => {
    expect(selectionFromSearch("")).toEqual({ metric: "", range: "24h", bucket: "hour", stat: "sum" });
  });

  it("sanitises unknown or invalid values from the URL", () => {
    expect(selectionFromSearch("?range=7d&bucket=minute&stat=median")).toEqual({
      metric: "",
      range: "7d",
      bucket: "hour",
      stat: "sum",
    });
    expect(selectionFromSearch("?range=forever&bucket=week").range).toBe("24h");
  });

  it("round-trips through the query string", () => {
    const selection = { metric: "checkout_latency_ms", range: "30d", bucket: "day" as const, stat: "max" as const };
    expect(selectionFromSearch(selectionToSearch(selection))).toEqual(selection);
  });

  it("re-validates the bucket when the range changes", () => {
    const current = { metric: "orders", range: "1h", bucket: "minute" as const, stat: "sum" as const };
    expect(updateSelection(current, { range: "30d" }).bucket).toBe("day");
    expect(updateSelection(current, { metric: "x" }).bucket).toBe("minute");
  });
});
