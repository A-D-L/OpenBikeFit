import {
  allowMotion,
  FIRST_READING_TIMEOUT_MS,
  imageUp,
  screenAngle,
  sendReading,
  type SensorLink,
  Vertical,
} from "./sensors";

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
    const v = new Vertical("granted", 0);
    expect(v.message(0)).toBeNull();
    v.push(null, null);
    expect(v.message(0)).toBeNull();
    v.push(0, G);
    expect(JSON.parse(v.message(0) ?? "")).toEqual({ up: [0, -G], angle: 0 });
    v.push(1, G);
    const [x] = (JSON.parse(v.message(0) ?? "") as { up: [number, number] }).up;
    expect(x).toBeCloseTo(0.2, 3);
  });

  it("sends the screen angle with the reading", () => {
    // Lets the computer's log tell a turned phone from axes that do not match the frames.
    const v = new Vertical("granted", 0);
    v.push(G, 0);
    expect(JSON.parse(v.message(90) ?? "")).toEqual({ up: [0, -G], angle: 90 });
  });
});

describe("motion problems shown on the phone", () => {
  it("says at once when motion is refused or missing", () => {
    expect(new Vertical("denied", 0).problem(0)).toBe("denied");
    expect(new Vertical("unavailable", 0).problem(0)).toBe("unavailable");
  });

  it("waits a moment for the first reading, then calls the sensor unavailable", () => {
    const v = new Vertical("granted", 1000);
    expect(v.problem(1000 + FIRST_READING_TIMEOUT_MS - 1)).toBeNull();
    v.push(null, null); // events without data: a browser that hides the sensor
    expect(v.problem(1000 + FIRST_READING_TIMEOUT_MS)).toBe("unavailable");
    v.push(0, G); // a late reading clears it
    expect(v.problem(1000 + FIRST_READING_TIMEOUT_MS + 500)).toBeNull();
  });

  it("sends nothing without a reading", () => {
    const sent: string[] = [];
    const link: SensorLink = { readyState: "open", send: (m) => sent.push(m) };
    sendReading(new Vertical("denied", 0), link, {});
    expect(sent).toEqual([]);
  });
});

describe("screen angle", () => {
  it("is read from screen.orientation", () => {
    expect(screenAngle({ orientation: { angle: 90 } })).toBe(90);
  });

  it("falls back to 0 where screen.orientation is missing (iOS Safari before 16.4)", () => {
    expect(screenAngle({})).toBe(0);
  });

  it("no longer breaks the sender where screen.orientation is missing", () => {
    const sent: string[] = [];
    const link: SensorLink = { readyState: "open", send: (m) => sent.push(m) };
    const v = new Vertical("granted", 0);
    v.push(0, G);
    expect(() => {
      sendReading(v, link, {});
    }).not.toThrow();
    expect(sent.map((m) => JSON.parse(m) as unknown)).toEqual([{ up: [0, -G], angle: 0 }]);
  });

  it("waits for the channel to open", () => {
    const sent: string[] = [];
    const link: SensorLink = { readyState: "connecting", send: (m) => sent.push(m) };
    const v = new Vertical("granted", 0);
    v.push(0, G);
    sendReading(v, link, { orientation: { angle: 0 } });
    expect(sent).toEqual([]);
  });
});

describe("motion permission", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("is unavailable without DeviceMotionEvent (desktop browsers, some privacy modes)", async () => {
    vi.stubGlobal("DeviceMotionEvent", undefined);
    await expect(allowMotion()).resolves.toBe("unavailable");
  });

  it("is granted where the browser does not ask (Android)", async () => {
    vi.stubGlobal("DeviceMotionEvent", {});
    await expect(allowMotion()).resolves.toBe("granted");
  });

  it("follows the answer where the browser asks (iOS)", async () => {
    vi.stubGlobal("DeviceMotionEvent", { requestPermission: () => Promise.resolve("granted") });
    await expect(allowMotion()).resolves.toBe("granted");
    vi.stubGlobal("DeviceMotionEvent", { requestPermission: () => Promise.resolve("denied") });
    await expect(allowMotion()).resolves.toBe("denied");
  });

  it("is denied when asking fails (not called from a tap)", async () => {
    vi.stubGlobal("DeviceMotionEvent", {
      requestPermission: () => Promise.reject(new DOMException("no", "NotAllowedError")),
    });
    await expect(allowMotion()).resolves.toBe("denied");
  });
});
