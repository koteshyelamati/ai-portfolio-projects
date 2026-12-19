import type { Bucket } from "../api/types";
import type { Selection } from "../components/Controls";
import { BUCKET_MS, bucketForPreset, findPreset } from "./range";

const STATS = new Set(["count", "sum", "avg", "min", "max"]);

/** Read the selection from the URL so a dashboard view can be bookmarked or shared. */
export function selectionFromSearch(search: string): Selection {
  const params = new URLSearchParams(search);
  const preset = findPreset(params.get("range") ?? "24h");
  const bucketParam = params.get("bucket");
  const bucket = bucketParam && bucketParam in BUCKET_MS ? (bucketParam as Bucket) : preset.defaultBucket;
  const stat = params.get("stat") ?? "sum";
  return {
    metric: params.get("metric") ?? "",
    range: preset.id,
    bucket: bucketForPreset(preset, bucket),
    stat: (STATS.has(stat) ? stat : "sum") as Selection["stat"],
  };
}

export function selectionToSearch(selection: Selection): string {
  const params = new URLSearchParams();
  if (selection.metric) params.set("metric", selection.metric);
  params.set("range", selection.range);
  params.set("bucket", selection.bucket);
  params.set("stat", selection.stat);
  return `?${params.toString()}`;
}

/** Apply a change, re-validating the bucket when the range changes. */
export function updateSelection(current: Selection, change: Partial<Selection>): Selection {
  const next = { ...current, ...change };
  next.bucket = bucketForPreset(findPreset(next.range), next.bucket);
  return next;
}
