// The phone's true vertical, sent to the computer to level the measurements (ARCHITECTURE.md §12).
//
// devicemotion gives the acceleration including gravity in the device's axes (x to the right
// of the screen held upright, y to its top); at rest it points up, away from the ground. The
// video frames follow the screen orientation, so the vector is turned into the image's pixel
// axes (x right, y down) using screen.orientation.angle. With rotation lock on, the angle
// stays 0 and a phone held sideways shows up as a quarter turn: that is what the computer needs.
//
// "The frames follow the screen orientation" holds because the engine (aiortc) does not
// negotiate the urn:3gpp:video-orientation (CVO) RTP extension: without it, libwebrtc browsers
// turn the frames themselves before encoding. The screen angle is sent with each reading so the
// engine's log can tell a turned phone from axes that do not match the frames (issue #46).
//
// Nothing is sent when motion is refused or unavailable: the page says why, and the computer
// reports the vertical as missing a few seconds after connecting.

export const SENSOR_CHANNEL = "sensors";
export const SEND_PERIOD_MS = 500;
/** Granted, but no usable reading by then: the browser hides the sensor (privacy modes). */
export const FIRST_READING_TIMEOUT_MS = 3000;
const SMOOTHING = 0.2; // exponential smoothing of the readings (hand or bike vibrations)

export type MotionAccess = "granted" | "denied" | "unavailable";
export type MotionProblem = "denied" | "unavailable";

export type Vec2 = [number, number];

/** Up (opposite gravity) in the image's pixel axes, from device-axis readings. */
export function imageUp(ax: number, ay: number, screenAngleDeg: number): Vec2 {
  const t = (-screenAngleDeg * Math.PI) / 180;
  const right: Vec2 = [Math.cos(t), Math.sin(t)];
  const top: Vec2 = [-Math.sin(t), Math.cos(t)];
  const x = ax * right[0] + ay * right[1];
  const yUp = ax * top[0] + ay * top[1];
  return [round(x), round(-yUp)];
}

function round(v: number): number {
  return Math.round(v * 1000) / 1000 + 0; // + 0 turns -0 into 0
}

/** screen.orientation.angle, or 0 where it is missing (iOS Safari before 16.4). */
export function screenAngle(display: { orientation?: { angle: number } }): number {
  return display.orientation?.angle ?? 0;
}

/** Smoothed vertical from devicemotion events. */
export class Vertical {
  private readonly access: MotionAccess;
  private readonly startedAt: number;
  private ax: number | null = null;
  private ay = 0;

  /** ``startedAt``: when the readings were first asked for (performance.now(), ms). */
  constructor(access: MotionAccess, startedAt: number) {
    this.access = access;
    this.startedAt = startedAt;
  }

  push(ax: number | null, ay: number | null): void {
    if (ax === null || ay === null || !Number.isFinite(ax) || !Number.isFinite(ay)) return;
    if (this.ax === null) {
      this.ax = ax;
      this.ay = ay;
      return;
    }
    this.ax += SMOOTHING * (ax - this.ax);
    this.ay += SMOOTHING * (ay - this.ay);
  }

  /** Why the computer gets no vertical, or null while it does (or may soon). */
  problem(now: number): MotionProblem | null {
    if (this.access !== "granted") return this.access;
    if (this.ax !== null) return null;
    return now - this.startedAt >= FIRST_READING_TIMEOUT_MS ? "unavailable" : null;
  }

  /** The message for the computer, or null before the first reading. */
  message(screenAngleDeg: number): string | null {
    if (this.ax === null) return null;
    return JSON.stringify({ up: imageUp(this.ax, this.ay, screenAngleDeg), angle: screenAngleDeg });
  }
}

/** The part of the data channel the readings need. */
export interface SensorLink {
  readonly readyState: RTCDataChannelState;
  send(data: string): void;
}

/** One tick of the sender: the latest reading, when there is one and the channel is open. */
export function sendReading(
  vertical: Vertical,
  link: SensorLink,
  display: { orientation?: { angle: number } },
): void {
  const message = vertical.message(screenAngle(display));
  if (link.readyState === "open" && message !== null) link.send(message);
}

interface MotionPermission {
  requestPermission?: () => Promise<"granted" | "denied">;
}

/** iOS asks before giving motion data; call it from the tap that starts the camera. */
export async function allowMotion(): Promise<MotionAccess> {
  if (typeof DeviceMotionEvent === "undefined") return "unavailable";
  const permission = DeviceMotionEvent as unknown as MotionPermission;
  const ask = permission.requestPermission;
  if (!ask) return "granted";
  try {
    return (await ask.call(permission)) === "granted" ? "granted" : "denied";
  } catch {
    return "denied"; // refused: the computer still finds the orientation from the rider
  }
}
