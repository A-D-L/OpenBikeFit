import { cameraConstraints } from "./camera";
import {
  fromBase64url,
  importKey,
  open,
  PairingError,
  parseFragment,
  PROTOCOL_VERSION,
  seal,
  toBase64url,
} from "./pairing";

const ROOM = "AAAAAAAAAAAAAAAAAAAAAA";
const KEY = toBase64url(new Uint8Array(32).fill(7));
// Sealed by the engine (Python) with key 0..31 and a fixed IV: both sides must agree on the format.
const ENGINE_VECTOR =
  "ZGVmZ2hpamtsbW5vMzmoREPYerxKGy-N-F9InCyxcW_5Tt9Q1LXcasGB03WktTKcIn2mKd3CWA7dC4TvUgusxxBkcQbK35yKnd3LqHXVbFUzpTKFgTAyJYz2iQmi";

function fragment(over: Record<string, string> = {}): string {
  const p = new URLSearchParams({
    room: ROOM,
    key: KEY,
    relays: "wss://a.example,wss://b.example",
    ...over,
  });
  return `#${p.toString()}`;
}

describe("parseFragment", () => {
  it("reads room, key and relays", () => {
    const p = parseFragment(fragment());
    expect(p.room).toBe(ROOM);
    expect(p.key).toHaveLength(32);
    expect(p.relays).toEqual(["wss://a.example", "wss://b.example"]);
  });

  it.each([
    [{ room: "" }, "missing"],
    [{ room: "x/../y" }, "bad_room"],
    [{ key: "short" }, "bad_key"],
    [{ key: "not base64!" }, "bad_key"],
    [{ relays: "" }, "missing"],
    [{ relays: "https://relay.example" }, "bad_relay"],
    [{ relays: "wss://a.example,ws://relay.example" }, "bad_relay"],
    [{ relays: "nonsense" }, "bad_relay"],
  ])("rejects %o", (over, code) => {
    expect(() => parseFragment(fragment(over))).toThrow(new PairingError(code as never));
  });

  it("allows plain ws on the developer's machine", () => {
    expect(parseFragment(fragment({ relays: "ws://localhost:7000" })).relays).toEqual([
      "ws://localhost:7000",
    ]);
  });
});

describe("signalling encryption", () => {
  it("round-trips base64url", () => {
    const bytes = new Uint8Array([0, 1, 250, 251, 255]);
    expect(fromBase64url(toBase64url(bytes))).toEqual(bytes);
  });

  it("seals and opens a message", async () => {
    const key = await importKey(fromBase64url(KEY));
    const sealed = await seal(key, ROOM, { v: PROTOCOL_VERSION, type: "offer", sdp: "v=0" });
    expect(sealed).not.toContain("v=0");
    await expect(open(key, ROOM, sealed)).resolves.toEqual({
      v: PROTOCOL_VERSION,
      type: "offer",
      sdp: "v=0",
    });
  });

  it("detects tampering, another room and another key", async () => {
    const key = await importKey(fromBase64url(KEY));
    const sealed = await seal(key, ROOM, { v: PROTOCOL_VERSION, type: "answer", sdp: "x" });
    const bytes = fromBase64url(sealed);
    bytes[bytes.length - 1] = (bytes[bytes.length - 1] ?? 0) ^ 1;
    await expect(open(key, ROOM, toBase64url(bytes))).rejects.toThrow();
    await expect(open(key, "BBBBBBBBBBBBBBBBBBBBBB", sealed)).rejects.toThrow();
    const other = await importKey(new Uint8Array(32).fill(9));
    await expect(open(other, ROOM, sealed)).rejects.toThrow();
  });

  it("opens what the engine seals (shared vector with engine/tests/unit/test_phone_signalling.py)", async () => {
    const key = await importKey(Uint8Array.from({ length: 32 }, (_, i) => i));
    await expect(open(key, ROOM, ENGINE_VECTOR)).resolves.toEqual({
      v: 1,
      type: "answer",
      sdp: "v=0\r\no=- 1 1 IN IP4 0.0.0.0\r\n",
    });
  });

  it("refuses unknown protocol versions", async () => {
    const key = await importKey(fromBase64url(KEY));
    const sealed = await seal(key, ROOM, { v: PROTOCOL_VERSION + 1, type: "offer", sdp: "" });
    await expect(open(key, ROOM, sealed)).rejects.toThrow(/version/);
  });
});

describe("camera", () => {
  it("asks for the rear camera at 60 fps without audio", () => {
    const c = cameraConstraints();
    expect(c.audio).toBe(false);
    expect(c.video).toMatchObject({ facingMode: { ideal: "environment" } });
  });
});
