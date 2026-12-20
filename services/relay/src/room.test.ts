import {
  base64url,
  isRole,
  isRoomId,
  MAX_MESSAGE_BYTES,
  MAX_MESSAGES_PER_PEER,
  newRoomId,
  ROOM_TTL_MS,
  RoomState,
} from "./room";

describe("room ids", () => {
  it("are 128 random bits in base64url", () => {
    const id = newRoomId((b) => b.fill(255));
    expect(id).toBe("_____________________w");
    expect(isRoomId(id)).toBe(true);
    expect(isRoomId("short")).toBe(false);
    expect(isRoomId("../../../etc/passwd/xyz")).toBe(false);
  });

  it("encode base64url without padding", () => {
    expect(base64url(new Uint8Array([251, 255]))).toBe("-_8");
  });

  it("accept only the two roles", () => {
    expect(isRole("host")).toBe(true);
    expect(isRole("camera")).toBe(true);
    expect(isRole("admin")).toBe(false);
    expect(isRole(null)).toBe(false);
  });
});

describe("RoomState", () => {
  it("joins one host and one camera", () => {
    const room = new RoomState(0);
    expect(room.join("host", 1)).toBeNull();
    expect(room.join("host", 2)).toBe("role_taken");
    expect(room.join("camera", 3)).toBeNull();
    room.leave("camera");
    expect(room.join("camera", 4)).toBeNull();
  });

  it("expires after five minutes", () => {
    const room = new RoomState(1000);
    expect(room.remainingMs(1000)).toBe(ROOM_TTL_MS);
    expect(room.join("host", 1000 + ROOM_TTL_MS)).toBe("expired");
    expect(room.remainingMs(1000 + 2 * ROOM_TTL_MS)).toBe(0);
  });

  it("forwards only to a present peer, within limits", () => {
    const room = new RoomState(0);
    room.join("host", 0);
    expect(room.forward("host", 10, 1)).toBe("no_peer");
    room.join("camera", 1);
    expect(room.forward("host", MAX_MESSAGE_BYTES + 1, 2)).toBe("too_large");
    for (let i = 0; i < MAX_MESSAGES_PER_PEER; i++) expect(room.forward("camera", 10, 3)).toBeNull();
    expect(room.forward("camera", 10, 3)).toBe("too_many");
    expect(room.forward("host", 10, ROOM_TTL_MS)).toBe("expired");
  });
});
