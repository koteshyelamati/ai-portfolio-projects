import { describe, expect, it } from "vitest";
import { niceScale, niceStep } from "./ticks";

describe("niceStep", () => {
  it.each([
    [0.7, 0.5],
    [1, 1],
    [1.3, 1],
    [1.6, 2],
    [3, 2],
    [4, 5],
    [7, 5],
    [8, 10],
    [109.4, 100],
    [0.04, 0.05],
  ])("rounds %f to the nearest 1-2-5 step %f", (rough, step) => {
    expect(niceStep(rough)).toBeCloseTo(step);
  });

  it("falls back to 1 for zero or invalid input", () => {
    expect(niceStep(0)).toBe(1);
    expect(niceStep(Number.NaN)).toBe(1);
  });
});

describe("niceScale", () => {
  it("uses 1-2-5 steps and ends on the first tick at or above the max", () => {
    const scale = niceScale(0, 437.6);
    expect(scale.step).toBe(100);
    expect(scale.ticks).toEqual([0, 100, 200, 300, 400, 500]);
    expect(scale.max).toBe(500);
  });

  it("produces clean decimals", () => {
    expect(niceScale(0, 0.9).ticks).toEqual([0, 0.2, 0.4, 0.6, 0.8, 1]);
    expect(niceScale(0, 0.3, 4).ticks).toEqual([0, 0.1, 0.2, 0.3]);
  });

  it("spans negative values through zero", () => {
    const scale = niceScale(-35, 80);
    expect(scale.ticks).toContain(0);
    expect(scale.min).toBeLessThanOrEqual(-35);
    expect(scale.max).toBeGreaterThanOrEqual(80);
  });

  it("gives flat series some headroom", () => {
    expect(niceScale(0, 0).ticks).toEqual([0, 0.2, 0.4, 0.6, 0.8, 1]);
    expect(niceScale(5, 5).min).toBe(0);
    expect(niceScale(-5, -5).max).toBe(0);
  });

  it("accepts swapped bounds", () => {
    expect(niceScale(10, 0)).toEqual(niceScale(0, 10));
  });
});
