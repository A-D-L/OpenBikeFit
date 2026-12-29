import type { ProfileOut } from "../../shared/api/types";

export type RangeOut = ProfileOut["ranges"][string];

const STEP = 10;

/** One axis per measure, wide enough for every profile: their bands can be compared. */
export function commonScale(profiles: ProfileOut[], metric: string): [number, number] {
  const ranges = profiles.flatMap((p) => p.ranges[metric] ?? []);
  if (ranges.length === 0) return [0, STEP];
  const low = Math.min(...ranges.map((r) => r.low));
  const high = Math.max(...ranges.map((r) => r.high));
  return [Math.max(0, Math.floor(low / STEP - 1) * STEP), Math.ceil(high / STEP + 1) * STEP];
}

/** The measures the profiles have a range for, in the order of the first profile naming them. */
export function rangedMetrics(profiles: ProfileOut[]): string[] {
  return [...new Set(profiles.flatMap((p) => Object.keys(p.ranges)))];
}
