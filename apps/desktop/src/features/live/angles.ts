// Angles of the filmed side on one preview frame, for the live curve (indicative only). Same
// definitions as the engine's domain/kinematics.py.
import type { PreviewFrame } from "../../shared/api/ws";
import { jointAngle, KP, type Point, toPoint } from "../../shared/overlay/skeleton";

/** The curves the rider can choose, with the measure whose target range is drawn behind. */
export const CURVES = {
  knee: "knee_bdc_flexion",
  hip: "hip_closed_angle",
  back: "back_angle",
  ankle: "ankle_bdc_angle",
} as const;
export type Curve = keyof typeof CURVES;
export const CURVE_NAMES = Object.keys(CURVES) as Curve[];

export type LiveAngles = Record<Curve, number | null>;

/** Degrees of the torso above the horizontal, whichever way the rider faces. */
function incline(hip: Point | null, shoulder: Point | null): number | null {
  if (!hip || !shoulder) return null;
  return (Math.atan2(hip.y - shoulder.y, Math.abs(shoulder.x - hip.x)) * 180) / Math.PI;
}

export function liveAngles(frame: PreviewFrame): LiveAngles {
  const points = frame.header.points;
  if (!points) return { knee: null, hip: null, back: null, ankle: null };
  const left = frame.header.side !== "right";
  const at = (l: number, r: number) => toPoint(points[left ? l : r]);
  const shoulder = at(KP.leftShoulder, KP.rightShoulder);
  const hip = at(KP.leftHip, KP.rightHip);
  const knee = at(KP.leftKnee, KP.rightKnee);
  const ankle = at(KP.leftAnkle, KP.rightAnkle);
  const extension = jointAngle(hip, knee, ankle);
  return {
    knee: extension === null ? null : 180 - extension,
    hip: jointAngle(shoulder, hip, knee),
    back: incline(hip, shoulder),
    ankle: jointAngle(knee, ankle, at(KP.leftToe, KP.rightToe)),
  };
}
