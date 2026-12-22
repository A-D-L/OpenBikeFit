import {
  BONES,
  exactIndex,
  fitContain,
  frameAt,
  frameTime,
  jointAngle,
  nearestIndex,
  playbackRow,
  project,
  toPoint,
} from "./skeleton";

describe("skeleton overlay", () => {
  it("has bones between the 19 canonical keypoints only", () => {
    for (const [a, b] of BONES) {
      expect(a).toBeGreaterThanOrEqual(0);
      expect(b).toBeLessThan(19);
    }
  });

  it("ignores missing or zero-confidence points", () => {
    expect(toPoint([null, null, 0])).toBeNull();
    expect(toPoint([10, 20, 0])).toBeNull();
    expect(toPoint(undefined)).toBeNull();
    expect(toPoint([10, 20, 0.9])).toEqual({ x: 10, y: 20, conf: 0.9 });
  });

  it("measures interior angles like the engine", () => {
    const a = { x: 0, y: 0, conf: 1 };
    const b = { x: 0, y: 10, conf: 1 };
    expect(jointAngle(a, b, { x: 0, y: 20, conf: 1 })).toBeCloseTo(180);
    expect(jointAngle(a, b, { x: 10, y: 10, conf: 1 })).toBeCloseTo(90);
    expect(jointAngle(a, b, b)).toBeNull();
    expect(jointAngle(a, null, b)).toBeNull();
  });

  it("letterboxes the source image into the drawing surface", () => {
    const fit = fitContain(1920, 1080, 960, 960);
    expect(fit.scale).toBeCloseTo(0.5);
    expect(fit.offsetX).toBe(0);
    expect(fit.offsetY).toBeCloseTo(210);
    expect(project({ x: 1920, y: 1080, conf: 1 }, fit)).toEqual({ x: 960, y: 750 });
  });

  it("finds the track sample nearest to the video time", () => {
    const ts = [0, 0.033, 0.066, 0.1];
    expect(nearestIndex(ts, -1)).toBe(0);
    expect(nearestIndex(ts, 0.05)).toBe(2);
    expect(nearestIndex(ts, 0.04)).toBe(1);
    expect(nearestIndex(ts, 5)).toBe(3);
    expect(nearestIndex([], 1)).toBe(-1);
  });
});

describe("replay with the skeleton (issue #42)", () => {
  // A live recording: the phone's clock starts near 80 s, frames about 33 ms apart.
  const frameTs = Array.from({ length: 60 }, (_, k) => 79.563 + k * 0.0333 + (k % 3) * 0.002);
  const fps = 30;

  it("draws the row of the frame on screen, not the first row (the frozen skeleton)", () => {
    const row = playbackRow(frameTs, frameTs, 0.5, fps);
    expect(row).toBe(15);
    expect(frameTs[row]).toBeCloseTo(80.06, 2);
    expect(nearestIndex(frameTs, 0.5)).toBe(0); // the old lookup, against video time
  });

  it("keeps the frame shown for the whole of its time on screen", () => {
    expect(frameAt((7 + 0.6) / fps, fps)).toBe(7); // late in the frame: not the next one
    expect(frameAt(0.233, fps)).toBe(7); // 7 / 30 rounded down to the millisecond by WebM
    expect(frameAt(7 / fps - 0.0004, fps)).toBe(7);
    expect(frameAt(0, fps)).toBe(0);
    expect(frameAt(frameTime(12, fps), fps)).toBe(12);
  });

  it("draws nothing over a frame that had no pose", () => {
    const trackTs = frameTs.filter((_, k) => k !== 7);
    expect(playbackRow(trackTs, frameTs, frameTime(7, fps), fps)).toBe(-1);
    expect(playbackRow(trackTs, frameTs, frameTime(8, fps), fps)).toBe(7);
  });

  it("stays on the last frame past the end", () => {
    expect(playbackRow(frameTs, frameTs, 100, fps)).toBe(59);
    expect(playbackRow([], [], 1, fps)).toBe(-1);
  });

  it("finds a sample only at its exact time", () => {
    expect(exactIndex([1, 2, 3], 2.0000001)).toBe(1);
    expect(exactIndex([1, 2, 3], 2.01)).toBe(-1);
    expect(exactIndex([1, 2, 3], 4)).toBe(-1);
    expect(exactIndex([], 1)).toBe(-1);
  });
});
