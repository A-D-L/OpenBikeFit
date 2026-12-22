// Live summary (issue #19): what the engine measured over the last strokes, as the screen shows it.
// Indicative values only: recommendations come from the reference recording (ARCHITECTURE.md D11).
import type { FindingOut, LiveSummaryPayload } from "../../shared/api/types";
import type { Tone } from "../../shared/ui/Badge";
import { findingTone } from "../session/advice";

export type LiveSummary = LiveSummaryPayload;

/** The three values of bike mode, in reading order. */
export const BIKE_METRICS = ["knee_bdc_flexion", "hip_closed_angle", "back_angle"] as const;
export type BikeMetric = (typeof BIKE_METRICS)[number];

export type Status = "ok" | "below" | "above" | "none";

export interface LiveValue {
  metric: string;
  value: number | null;
  sd: number | null;
  finding: FindingOut | undefined;
  status: Status;
  tone: Tone | "neutral";
}

export function liveValue(summary: LiveSummary | null, metric: string): LiveValue {
  const m = summary?.metrics[metric];
  const finding = summary?.findings.find((f) => f.metric === metric);
  const value = m?.median ?? null;
  let status: Status = "none";
  if (finding && value !== null) {
    if (finding.verdict === "in_range") status = "ok";
    else if (finding.verdict !== "unknown") status = finding.verdict;
  }
  return {
    metric,
    value,
    sd: m?.sd ?? null,
    finding,
    status,
    tone: finding && value !== null ? findingTone(finding) : "neutral",
  };
}

/** The last ``windowS`` seconds of a value computed on every preview frame (the sparkline). */
export class RollingSeries {
  readonly ts: number[] = [];
  readonly values: (number | null)[] = [];

  constructor(private readonly windowS = 10) {}

  push(ts: number, value: number | null): void {
    const last = this.ts.at(-1);
    if (last !== undefined && ts <= last) this.clear(); // the source restarted its clock
    this.ts.push(ts);
    this.values.push(value);
    while (this.ts.length > 0 && (this.ts[0] ?? ts) < ts - this.windowS) {
      this.ts.shift();
      this.values.shift();
    }
  }

  clear(): void {
    this.ts.length = 0;
    this.values.length = 0;
  }
}
