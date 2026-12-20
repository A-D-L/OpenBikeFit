// The phone's true vertical, sent to the computer to level the measurements (ARCHITECTURE.md §12).
//
// devicemotion gives the acceleration including gravity in the device's axes (x to the right
// of the screen held upright, y to its top); at rest it points up, away from the ground. The
// video frames follow the screen orientation, so the vector is turned into the image's pixel
// axes (x right, y down) using screen.orientation.angle. With rotation lock on, the angle
// stays 0 and a phone held sideways shows up as a quarter turn: that is what the computer needs.

export const SENSOR_CHANNEL = "sensors";
export const SEND_PERIOD_MS = 500;
const SMOOTHING = 0.2; // exponential smoothing of the readings (hand or bike vibrations)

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

/** Smoothed vertical from devicemotion events. */
export class Vertical {
  private ax: number | null = null;
  private ay = 0;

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

  /** The message for the computer, or null before the first reading. */
  message(screenAngleDeg: number): string | null {
    if (this.ax === null) return null;
    return JSON.stringify({ up: imageUp(this.ax, this.ay, screenAngleDeg) });
  }
}

interface MotionPermission {
  requestPermission?: () => Promise<"granted" | "denied">;
}

/** iOS asks before giving motion data; call it from the tap that starts the camera. */
export async function allowMotion(): Promise<boolean> {
  if (typeof DeviceMotionEvent === "undefined") return false;
  const ask = (DeviceMotionEvent as unknown as MotionPermission).requestPermission;
  if (!ask) return true;
  try {
    return (await ask()) === "granted";
  } catch {
    return false; // refused: the computer still finds the orientation from the rider
  }
}
