import type { Bucket, DimensionFilter } from "../api/types";
import type { Selection } from "../components/Controls";
import { BUCKET_MS, bucketForPreset, findPreset } from "./range";

const STATS = new Set(["count", "sum", "avg", "min", "max"]);
// Mirrors the API's limits so a hand-edited URL can't produce a guaranteed 400.
const DIMENSION_KEY = /^[A-Za-z0-9_-]{1,64}$/;
export const MAX_DIMENSION_FILTERS = 5;

/** `?dim=region:eu-west-1&dim=tier:pro` -> `{region: "eu-west-1", tier: "pro"}`; bad pairs are dropped. */
export function dimsFromParams(params: URLSearchParams): DimensionFilter {
  const dims: DimensionFilter = {};
  for (const raw of params.getAll("dim")) {
    const at = raw.indexOf(":");
    const key = at > 0 ? raw.slice(0, at) : "";
    const value = at > 0 ? raw.slice(at + 1) : "";
    if (!DIMENSION_KEY.test(key) || !value || value.includes(",") || key in dims) continue;
    if (Object.keys(dims).length >= MAX_DIMENSION_FILTERS) break;
    dims[key] = value;
  }
  return dims;
}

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
    dims: dimsFromParams(params),
    live: params.get("live") === "1",
  };
}

export function selectionToSearch(selection: Selection): string {
  const params = new URLSearchParams();
  if (selection.metric) params.set("metric", selection.metric);
  params.set("range", selection.range);
  params.set("bucket", selection.bucket);
  params.set("stat", selection.stat);
  for (const key of Object.keys(selection.dims).sort()) params.append("dim", `${key}:${selection.dims[key]}`);
  if (selection.live) params.set("live", "1");
  return `?${params.toString()}`;
}

/**
 * Apply a change, re-validating the bucket when the range changes. Switching
 * metric clears the dimension filter: dimensions belong to a metric, and a
 * filter that matches nothing for the new one would just show an empty chart.
 */
export function updateSelection(current: Selection, change: Partial<Selection>): Selection {
  const next = { ...current, ...change };
  if (change.metric !== undefined && change.metric !== current.metric && change.dims === undefined) next.dims = {};
  next.bucket = bucketForPreset(findPreset(next.range), next.bucket);
  return next;
}
