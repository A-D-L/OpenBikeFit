import { imageUp, Vertical } from "./sensors";

const G = 9.81;

describe("vertical in the image", () => {
  it("is the image's top when the phone is upright", () => {
    expect(imageUp(0, G, 0)).toEqual([0, -G]);
  });

  it("is the image's right for a phone held sideways with rotation lock on", () => {
    // Turned counterclockwise: the device's right edge faces up; the screen stays portrait.
    expect(imageUp(G, 0, 0)).toEqual([G, 0]);
  });

  it("is the image's top again once the screen follows the phone", () => {
    // Same phone, rotation lock off: the screen turns 90° and the image with it.
    expect(imageUp(G, 0, 90)).toEqual([0, -G]);
    expect(imageUp(-G, 0, 270)).toEqual([0, -G]);
  });

  it("keeps a small tilt", () => {
    const [x, y] = imageUp(G * Math.sin(0.05), G * Math.cos(0.05), 0);
    expect(x).toBeCloseTo(G * Math.sin(0.05), 2);
    expect(y).toBeCloseTo(-G * Math.cos(0.05), 2);
  });
});

describe("smoothed readings", () => {
  it("waits for a reading, then smooths", () => {
    const v = new Vertical();
    expect(v.message(0)).toBeNull();
    v.push(null, null);
    expect(v.message(0)).toBeNull();
    v.push(0, G);
    expect(JSON.parse(v.message(0) ?? "")).toEqual({ up: [0, -G] });
    v.push(1, G);
    const [x] = (JSON.parse(v.message(0) ?? "") as { up: [number, number] }).up;
    expect(x).toBeCloseTo(0.2, 3);
  });
});
