import { cameraError, cameraReleaser, linkMessage } from "./link";

describe("link state shown on the phone", () => {
  it("is live once connected", () => {
    expect(linkMessage("connected", false)).toBe("live");
    expect(linkMessage("connected", true)).toBe("live");
  });

  it("treats a disconnection as temporary: the browser may recover it", () => {
    expect(linkMessage("disconnected", true)).toBe("interrupted");
  });

  it("tells a lost link from a first connection that never worked", () => {
    // The computer hanging up shows here as "failed" too: the text must not blame the Wi-Fi.
    expect(linkMessage("failed", true)).toBe("lost");
    expect(linkMessage("failed", false)).toBe("failed");
    expect(linkMessage("closed", true)).toBe("lost");
  });

  it("says nothing while negotiating", () => {
    expect(linkMessage("new", false)).toBeNull();
    expect(linkMessage("connecting", false)).toBeNull();
  });
});

describe("camera errors", () => {
  it("tells a busy camera from a refused one", () => {
    expect(cameraError(new DOMException("in use", "NotReadableError"))).toBe("busy");
    expect(cameraError(new DOMException("aborted", "AbortError"))).toBe("busy");
    expect(cameraError(new DOMException("no", "NotAllowedError"))).toBe("denied");
    expect(cameraError(new DOMException("http", "SecurityError"))).toBe("denied");
  });

  it("keeps anything else apart", () => {
    expect(cameraError(new DOMException("fps", "OverconstrainedError"))).toBe("other");
    expect(cameraError(new Error("boom"))).toBe("other");
    expect(cameraError("text")).toBe("other");
    expect(cameraError(null)).toBe("other");
  });
});

describe("camera release", () => {
  it("stops every track and the wake lock, once", () => {
    const stopped: string[] = [];
    const stream = {
      getTracks: () => [
        {
          stop: () => {
            stopped.push("video");
          },
        },
        {
          stop: () => {
            stopped.push("other");
          },
        },
      ],
    };
    let released = 0;
    const wakeLock = {
      release: () => {
        released += 1;
        return Promise.resolve();
      },
    };
    const release = cameraReleaser(stream, wakeLock);
    release();
    release();
    expect(stopped).toEqual(["video", "other"]);
    expect(released).toBe(1);
  });

  it("works without a wake lock", () => {
    let stops = 0;
    const track = {
      stop: () => {
        stops += 1;
      },
    };
    const release = cameraReleaser({ getTracks: () => [track] }, null);
    release();
    expect(stops).toBe(1);
  });
});
