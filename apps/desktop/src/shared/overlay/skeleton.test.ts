import { BONES, fitContain, jointAngle, nearestIndex, project, toPoint } from "./skeleton";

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
