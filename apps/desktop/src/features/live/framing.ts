// Framing assistant (#12): the engine checks every live frame; the screen shows an issue
// only when it persists, so a single missed detection does not make the advice flicker.

export type FramingIssue =
  | "no_rider"
  | "joints_hidden"
  | "rider_too_small"
  | "too_close_to_edge"
  | "camera_not_side_on";

/** Frames considered (about one second of live preview). */
export const FRAMING_WINDOW = 15;
/** Share of those frames an issue must appear in to be shown. */
export const FRAMING_MAJORITY = 0.6;

export class FramingVote {
  private readonly frames: FramingIssue[][] = [];

  constructor(
    private readonly window = FRAMING_WINDOW,
    private readonly majority = FRAMING_MAJORITY,
  ) {}

  /** Add a frame's issues; returns the issues that persist, in a stable order. */
  push(issues: readonly FramingIssue[]): FramingIssue[] {
    this.frames.push([...issues]);
    if (this.frames.length > this.window) this.frames.shift();
    const counts = new Map<FramingIssue, number>();
    for (const frame of this.frames) {
      for (const issue of frame) counts.set(issue, (counts.get(issue) ?? 0) + 1);
    }
    const needed = this.majority * this.frames.length;
    return ORDER.filter((issue) => (counts.get(issue) ?? 0) >= needed);
  }
}

/** Most fundamental first: there is no point fixing the distance before the rider is seen. */
const ORDER: FramingIssue[] = [
  "no_rider",
  "camera_not_side_on",
  "too_close_to_edge",
  "rider_too_small",
  "joints_hidden",
];
