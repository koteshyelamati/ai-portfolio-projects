import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { SeriesPoint } from "../api/types";
import { layoutChart, SeriesChart } from "./SeriesChart";

function point(start: string, sum: number | null, count = sum === null ? 0 : 1): SeriesPoint {
  return { start, count, sum: sum ?? 0, avg: sum, min: sum, max: sum };
}

const points = [point("2026-12-19T09:00:00Z", 4), point("2026-12-19T10:00:00Z", null), point("2026-12-19T11:00:00Z", 8)];

describe("layoutChart", () => {
  it("scales bars to a round axis maximum and leaves empty buckets flat", () => {
    const { bars, max } = layoutChart(points, "avg");
    expect(max).toBe(8);
    expect(bars[2]!.height).toBeCloseTo(bars[0]!.height * 2);
    expect(bars[1]!.value).toBeNull();
    expect(bars[1]!.height).toBe(0);
  });

  it("handles negative values with a zero baseline", () => {
    const { bars } = layoutChart([point("a", -2), point("b", 2)], "avg");
    expect(bars[0]!.height).toBeCloseTo(bars[1]!.height);
    expect(bars[0]!.y).toBeGreaterThan(bars[1]!.y); // negative bar hangs below the baseline
  });

  it("puts gridlines on round values above the tallest bar", () => {
    const { ticks, max, bars } = layoutChart([point("a", 437.6), point("b", 120)], "avg");
    expect(ticks.map((t) => t.value)).toEqual([0, 100, 200, 300, 400, 500]);
    expect(max).toBe(500);
    expect(bars[0]!.y).toBeGreaterThan(ticks[5]!.y); // the bar stops below the top gridline
  });

  it("does not divide by zero for all-zero data", () => {
    const { bars } = layoutChart([point("a", 0)], "sum");
    expect(Number.isFinite(bars[0]!.y)).toBe(true);
  });
});

describe("SeriesChart", () => {
  it("renders one bar per non-empty bucket plus an accessible table", () => {
    const { container } = render(<SeriesChart points={points} bucket="hour" stat="avg" metric="latency_ms" />);
    expect(screen.getByRole("img", { name: "avg of latency_ms per hour" })).toBeInTheDocument();
    expect(container.querySelectorAll("rect.bar")).toHaveLength(2);
    expect(screen.getAllByRole("row")).toHaveLength(4);
  });

  it("shows an empty state when the range has no events", () => {
    render(<SeriesChart points={[point("a", null)]} bucket="hour" stat="sum" metric="orders" />);
    expect(screen.getByText("No events for orders in this range.")).toBeInTheDocument();
  });
});
