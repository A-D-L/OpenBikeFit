// Drawing of the canonical 19-keypoint skeleton (ARCHITECTURE.md §6) over a video or preview.
// Style: docs/design/theme/CHARTE.md, "Superposition sur la vidéo".
import type { Keypoint } from "../api/types";

export const KP = {
  nose: 0,
  leftShoulder: 1,
  rightShoulder: 2,
  leftElbow: 3,
  rightElbow: 4,
  leftWrist: 5,
  rightWrist: 6,
  leftEar: 7,
  rightEar: 8,
  leftHip: 9,
  rightHip: 10,
  leftKnee: 11,
  rightKnee: 12,
  leftAnkle: 13,
  rightAnkle: 14,
  leftHeel: 15,
  rightHeel: 16,
  leftToe: 17,
  rightToe: 18,
} as const;

export const BONES: readonly (readonly [number, number])[] = [
  [1, 2], [1, 3], [3, 5], [2, 4], [4, 6], [1, 9], [2, 10], [9, 10],
  [9, 11], [11, 13], [10, 12], [12, 14],
  [13, 15], [15, 17], [13, 17], [14, 16], [16, 18], [14, 18],
  [0, 7], [0, 8],
];

export const LOW_CONFIDENCE = 0.5;
export const POSE_COLOUR = "#3DD6F5";
export const ACCENT = "#C8F03C";
const LINE_WIDTH = 3;
const POINT_RADIUS = 3;
const LOW_ALPHA = 0.35;

export interface Point {
  x: number;
  y: number;
  conf: number;
}

/** Parse an engine keypoint; null when the model did not provide it. */
export function toPoint(k: Keypoint | undefined): Point | null {
  if (!k) return null;
  const [x, y, conf] = k;
  if (x == null || y == null || conf == null || conf <= 0) return null;
  return { x, y, conf };
}

/** Scale from source-image pixels to a drawing surface that letterboxes the image. */
export interface Fit {
  scale: number;
  offsetX: number;
  offsetY: number;
}

export function fitContain(srcW: number, srcH: number, dstW: number, dstH: number): Fit {
  const scale = Math.min(dstW / srcW, dstH / srcH);
  return { scale, offsetX: (dstW - srcW * scale) / 2, offsetY: (dstH - srcH * scale) / 2 };
}

export function project(p: Point, fit: Fit): { x: number; y: number } {
  return { x: fit.offsetX + p.x * fit.scale, y: fit.offsetY + p.y * fit.scale };
}

/** Interior angle ABC in degrees (180 = straight), or null if a point is missing. */
export function jointAngle(a: Point | null, b: Point | null, c: Point | null): number | null {
  if (!a || !b || !c) return null;
  const ux = a.x - b.x;
  const uy = a.y - b.y;
  const vx = c.x - b.x;
  const vy = c.y - b.y;
  const norm = Math.hypot(ux, uy) * Math.hypot(vx, vy);
  if (norm === 0) return null;
  const cos = Math.min(1, Math.max(-1, (ux * vx + uy * vy) / norm));
  return (Math.acos(cos) * 180) / Math.PI;
}

export function drawSkeleton(
  ctx: CanvasRenderingContext2D,
  keypoints: readonly Keypoint[],
  fit: Fit,
  highlightSide: "left" | "right" | null = null,
): void {
  const points = keypoints.map(toPoint);
  ctx.lineCap = "round";
  ctx.lineWidth = LINE_WIDTH;
  ctx.strokeStyle = POSE_COLOUR;
  for (const [i, j] of BONES) {
    const a = points[i];
    const b = points[j];
    if (!a || !b) continue;
    ctx.globalAlpha = Math.min(a.conf, b.conf) < LOW_CONFIDENCE ? LOW_ALPHA : 1;
    const pa = project(a, fit);
    const pb = project(b, fit);
    ctx.beginPath();
    ctx.moveTo(pa.x, pa.y);
    ctx.lineTo(pb.x, pb.y);
    ctx.stroke();
  }
  for (const p of points) {
    if (!p) continue;
    const q = project(p, fit);
    ctx.globalAlpha = p.conf < LOW_CONFIDENCE ? LOW_ALPHA : 1;
    ctx.fillStyle = POSE_COLOUR;
    ctx.beginPath();
    ctx.arc(q.x, q.y, POINT_RADIUS, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.globalAlpha = 1;
  if (highlightSide) drawKneeArc(ctx, points, fit, highlightSide);
}

function drawKneeArc(
  ctx: CanvasRenderingContext2D,
  points: (Point | null)[],
  fit: Fit,
  side: "left" | "right",
): void {
  const hip = points[side === "left" ? KP.leftHip : KP.rightHip] ?? null;
  const knee = points[side === "left" ? KP.leftKnee : KP.rightKnee] ?? null;
  const ankle = points[side === "left" ? KP.leftAnkle : KP.rightAnkle] ?? null;
  const angle = jointAngle(hip, knee, ankle);
  if (angle === null || !hip || !knee || !ankle) return;
  const k = project(knee, fit);
  const h = project(hip, fit);
  const a = project(ankle, fit);
  const start = Math.atan2(h.y - k.y, h.x - k.x);
  const end = Math.atan2(a.y - k.y, a.x - k.x);
  ctx.strokeStyle = ACCENT;
  ctx.lineWidth = 2;
  ctx.beginPath();
  // Draw the short way round, which is the interior angle.
  const delta = ((end - start + 3 * Math.PI) % (2 * Math.PI)) - Math.PI;
  ctx.arc(k.x, k.y, 28, start, start + delta, delta < 0);
  ctx.stroke();
  const flexion = Math.round(180 - angle);
  ctx.font = "600 13px 'JetBrains Mono', monospace";
  ctx.fillStyle = "rgba(8, 10, 12, 0.8)";
  ctx.fillRect(k.x + 32, k.y - 12, 52, 22);
  ctx.fillStyle = "#E8ECEF";
  ctx.fillText(`${flexion}°`, k.x + 38, k.y + 4);
}

// Playback copies (issue #42): frame k of the copy is shown from k / fps seconds and was taken
// at `ts[k]` on the track's clock. WebM rounds presentation times to the millisecond: the
// slack absorbs that rounding, and stays under a quarter frame.
const PTS_SLACK_S = 0.002;
const SAME_TS_S = 1e-6;

/** Frame of a constant-rate video on screen at `mediaTime` (seconds). */
export function frameAt(mediaTime: number, fps: number): number {
  const slack = Math.min(PTS_SLACK_S, 0.25 / fps);
  return Math.max(0, Math.floor((mediaTime + slack) * fps));
}

/** Time to seek to for frame `k`: its middle, away from both of its edges. */
export function frameTime(k: number, fps: number): number {
  return (k + 0.5) / fps;
}

/** Index of the sample taken at `t` (to the microsecond), or -1; `ts` must be increasing. */
export function exactIndex(ts: readonly number[], t: number): number {
  let lo = 0;
  let hi = ts.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if ((ts[mid] ?? 0) < t - SAME_TS_S) lo = mid + 1;
    else hi = mid;
  }
  const found = ts[lo];
  return found !== undefined && Math.abs(found - t) <= SAME_TS_S ? lo : -1;
}

/**
 * Track row to draw over a playback copy at `mediaTime`: the row of the very frame on screen,
 * or -1 when that frame had no pose (nothing is drawn rather than another frame's skeleton).
 */
export function playbackRow(
  trackTs: readonly number[],
  frameTs: readonly number[],
  mediaTime: number,
  fps: number,
): number {
  const t = frameTs[Math.min(frameAt(mediaTime, fps), frameTs.length - 1)];
  return t === undefined ? -1 : exactIndex(trackTs, t);
}

/** Index of the track sample closest to `t` (seconds); `ts` must be increasing. */
export function nearestIndex(ts: readonly number[], t: number): number {
  if (ts.length === 0) return -1;
  let lo = 0;
  let hi = ts.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if ((ts[mid] ?? 0) < t) lo = mid + 1;
    else hi = mid;
  }
  if (lo > 0 && Math.abs((ts[lo - 1] ?? 0) - t) <= Math.abs((ts[lo] ?? 0) - t)) return lo - 1;
  return lo;
}
