import { useTranslation } from "react-i18next";

import type { ProfileOut } from "../../shared/api/types";
import { type P, posture } from "./posture";

const xy = (p: P) => `${p.x.toFixed(1)} ${p.y.toFixed(1)}`;
const line = (...points: P[]) => `M${points.map(xy).join("L")}`;

const REAR = { x: -41, y: -7 };
const FRONT = { x: 60, y: -7 };
const WHEEL = 33;
const BOTTOM = { x: 0, y: 0 };
const HEAD_LOW = { x: 48, y: -42 };
const HEAD_TOP = { x: 46, y: -54 };
const SEAT_JOINT = { x: -15.5, y: -52 };

/** The rider in the middle of the profile's ranges; the numbers are in the list below it. */
export function PostureSketch({ profile }: { profile: ProfileOut }) {
  const { t } = useTranslation();
  const p = posture(profile.ranges);
  const seat = { x: p.hip.x, y: p.hip.y + 8 };
  const range = (metric: string) => {
    const r = profile.ranges[metric];
    return r ? `${String(r.low)}–${String(r.high)}°` : null;
  };
  const labels: [P, string | null, number, number, "start" | "end"][] = [
    [p.knee, range("knee_bdc_flexion"), 6, 2, "start"],
    [p.hip, range("back_angle"), -7, -5, "end"],
    [p.elbow, range("elbow_flexion"), 6, -4, "start"],
  ];
  return (
    <svg
      viewBox="-85 -128 195 166"
      role="img"
      aria-label={t("profiles.sketch", { name: profile.name })}
      className="posture"
    >
      <g className="posture-bike">
        <circle cx={REAR.x} cy={REAR.y} r={WHEEL} />
        <circle cx={FRONT.x} cy={FRONT.y} r={WHEEL} />
        <path d={line(seat, BOTTOM, HEAD_LOW, SEAT_JOINT, REAR, BOTTOM)} />
        <path d={line(FRONT, HEAD_TOP, p.wrist)} />
        <path d={`M${xy({ x: seat.x - 9, y: seat.y })}h20M0 0V17`} />
        <circle r={8} />
      </g>
      <g className="posture-rider">
        <path d={line(p.shoulder, p.hip, p.knee, p.ankle, p.toe)} />
        <path d={line(p.shoulder, p.elbow, p.wrist)} />
        <circle cx={p.head.x} cy={p.head.y} r={8} />
      </g>
      {labels.map(([at, text, dx, dy, anchor], i) =>
        text === null ? null : (
          <g key={i} className="posture-label">
            <circle cx={at.x} cy={at.y} r={3} />
            <text x={at.x + dx} y={at.y + dy} textAnchor={anchor}>
              {text}
            </text>
          </g>
        ),
      )}
    </svg>
  );
}
