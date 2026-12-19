import { describe, expect, it } from "vitest";
import { formatBucketLabel, formatRelative, formatValue } from "./format";
import { allowedBuckets, bucketForPreset, findPreset, MAX_POINTS, BUCKET_MS, PRESETS, rangeFor } from "./range";

describe("range presets", () => {
  it("never offers a bucket that exceeds the API's point limit", () => {
    for (const preset of PRESETS) {
      for (const bucket of allowedBuckets(preset)) {
        expect(preset.durationMs / BUCKET_MS[bucket] + 1).toBeLessThanOrEqual(MAX_POINTS);
      }
      expect(allowedBuckets(preset)).toContain(preset.defaultBucket);
    }
  });

  it("drops minute buckets for long ranges and day buckets for short ones", () => {
    expect(allowedBuckets(findPreset("1h"))).toEqual(["minute", "hour"]);
    expect(allowedBuckets(findPreset("7d"))).toEqual(["hour", "day"]);
  });

  it("keeps a still-valid bucket and resets an invalid one", () => {
    expect(bucketForPreset(findPreset("30d"), "hour")).toBe("hour");
    expect(bucketForPreset(findPreset("30d"), "minute")).toBe("day");
  });

  it("falls back to 24h for unknown ids and computes the window", () => {
    const now = new Date("2026-12-19T12:00:00Z");
    const preset = findPreset("nope");
    expect(preset.id).toBe("24h");
    expect(rangeFor(preset, now).from.toISOString()).toBe("2026-12-18T12:00:00.000Z");
  });
});

describe("formatting", () => {
  it("formats values", () => {
    expect(formatValue(null)).toBe("—");
    expect(formatValue(3.14159)).toBe("3.14");
    expect(formatValue(1234)).toBe("1,234");
    expect(formatValue(1_250_000)).toBe("1.3M");
  });

  it("labels buckets by granularity", () => {
    const iso = "2026-12-19T09:30:00Z";
    expect(formatBucketLabel("2026-12-19T09:00:00Z", "hour", "UTC")).toBe("Dec 19, 09:00");
    expect(formatBucketLabel(iso, "day", "UTC")).toBe("Dec 19");
    expect(formatBucketLabel(iso, "minute", "UTC")).toBe("09:30");
  });

  it("formats relative times", () => {
    const now = new Date("2026-12-19T12:00:00Z");
    expect(formatRelative("2026-12-19T11:59:30Z", now)).toBe("just now");
    expect(formatRelative("2026-12-19T11:15:00Z", now)).toBe("45 min ago");
    expect(formatRelative("2026-12-19T02:00:00Z", now)).toBe("10 h ago");
    expect(formatRelative("2026-12-14T12:00:00Z", now)).toBe("5 days ago");
  });
});
