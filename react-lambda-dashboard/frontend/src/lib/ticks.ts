/**
 * Axis ticks at "nice" steps (1, 2 or 5 × 10ⁿ) that cover [min, max].
 *
 * The axis is widened to the outer ticks, so the top gridline is a round
 * number above the tallest bar instead of the raw maximum (e.g. 0–500 rather
 * than 0–437.6).
 */
export interface NiceScale {
  min: number;
  max: number;
  step: number;
  ticks: number[];
}

export function niceStep(rough: number): number {
  if (!(rough > 0) || !Number.isFinite(rough)) return 1;
  const exponent = Math.floor(Math.log10(rough));
  const magnitude = 10 ** exponent;
  const fraction = rough / magnitude;
  // Round to the nearest 1-2-5 step on a log scale (thresholds at √2, √10, √50),
  // so the tick count stays close to the target instead of always rounding up.
  const nice = fraction >= Math.sqrt(50) ? 10 : fraction >= Math.sqrt(10) ? 5 : fraction >= Math.SQRT2 ? 2 : 1;
  return nice * magnitude;
}

// Strip float noise like 0.30000000000000004 from multiples of the step.
const clean = (value: number) => Number(value.toPrecision(12));

export function niceScale(min: number, max: number, targetTicks = 5): NiceScale {
  if (min > max) [min, max] = [max, min];
  if (min === max) {
    // A flat series: give it a unit of headroom so the bars are visible.
    if (min === 0) max = 1;
    else if (min > 0) min = 0;
    else max = 0;
  }
  const step = niceStep((max - min) / Math.max(1, targetTicks - 1));
  const lo = clean(Math.floor(min / step) * step);
  const hi = clean(Math.ceil(max / step) * step);
  const ticks: number[] = [];
  for (let i = 0; lo + i * step <= hi + step / 2; i++) ticks.push(clean(lo + i * step));
  return { min: lo, max: hi, step, ticks };
}
