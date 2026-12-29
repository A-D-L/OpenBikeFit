// The posture a profile aims for, drawn from the middle of its target ranges: an illustration,
// not a measure. Lengths in centimetres, origin at the bottom bracket, x forward, y down.
import type { ProfileOut } from "../../shared/api/types";

export interface P {
  x: number;
  y: number;
}

export interface Posture {
  ankle: P;
  toe: P;
  knee: P;
  hip: P;
  shoulder: P;
  elbow: P;
  wrist: P;
  head: P;
}

const RAD = Math.PI / 180;
const LEG = 42; // thigh and shin
const CRANK = 17;
const TORSO = 50;
const UPPER_ARM = 28;
const FOREARM = 27;
const NECK = 17;
const LEG_LINE_DEG = 105; // from the pedal up to the hip, slightly backwards
const REACH_LINE_DEG = -48; // from the shoulder down to the hands
const NECK_LIFT_DEG = 22;
/** Used when a profile has no range for a measure. */
const NEUTRAL = { knee_bdc_flexion: 38, back_angle: 45, elbow_flexion: 20 };

function middle(ranges: ProfileOut["ranges"], metric: keyof typeof NEUTRAL): number {
  const range = ranges[metric];
  return range ? (range.low + range.high) / 2 : NEUTRAL[metric];
}

/** The point at `length` from `from`, `deg` above the horizontal. */
function along(from: P, length: number, deg: number): P {
  return {
    x: from.x + length * Math.cos(deg * RAD),
    y: from.y - length * Math.sin(deg * RAD),
  };
}

export function posture(ranges: ProfileOut["ranges"]): Posture {
  const flexion = middle(ranges, "knee_bdc_flexion");
  const back = middle(ranges, "back_angle");
  const bend = middle(ranges, "elbow_flexion");
  const ankle = { x: 0, y: CRANK - 3 };
  const hip = along(ankle, 2 * LEG * Math.cos((flexion / 2) * RAD), LEG_LINE_DEG);
  const shoulder = along(hip, TORSO, back);
  const elbow = along(shoulder, UPPER_ARM, REACH_LINE_DEG - bend / 2);
  return {
    ankle,
    toe: { x: 12, y: CRANK + 2 },
    knee: along(ankle, LEG, LEG_LINE_DEG - flexion / 2),
    hip,
    shoulder,
    elbow,
    wrist: along(elbow, FOREARM, REACH_LINE_DEG + bend / 2),
    head: along(shoulder, NECK, back + NECK_LIFT_DEG),
  };
}
