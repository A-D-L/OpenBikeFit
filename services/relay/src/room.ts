// Pure rules of a pairing room (ARCHITECTURE.md §12), kept apart from the Workers runtime so
// that they can be unit tested.
//
// A room joins exactly two peers, the engine ("host") and the phone page ("camera"), for at most
// ROOM_TTL_MS. The relay forwards their messages without reading them: offers and answers are
// encrypted with a key that only travels in the QR code fragment, which browsers never send.

export const ROOM_TTL_MS = 5 * 60 * 1000;
export const MAX_MESSAGE_BYTES = 64 * 1024;
export const MAX_MESSAGES_PER_PEER = 64;
export const ROOM_ID_BYTES = 16;

export type Role = "host" | "camera";

export function isRole(value: string | null): value is Role {
  return value === "host" || value === "camera";
}

export function otherRole(role: Role): Role {
  return role === "host" ? "camera" : "host";
}

/** Room ids are 128 random bits, base64url: unguessable, URL safe. */
export function isRoomId(value: string): boolean {
  return /^[A-Za-z0-9_-]{22}$/.test(value);
}

export function newRoomId(random: (bytes: Uint8Array) => Uint8Array): string {
  return base64url(random(new Uint8Array(ROOM_ID_BYTES)));
}

export function base64url(bytes: Uint8Array): string {
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export type JoinRefusal = "expired" | "role_taken";
export type ForwardRefusal = "expired" | "too_large" | "too_many" | "no_peer";

/** State of one room; time is injected so the rules can be tested. */
export class RoomState {
  private readonly peers = new Set<Role>();
  private readonly sent: Record<Role, number> = { host: 0, camera: 0 };

  constructor(readonly createdAt: number) {}

  expired(now: number): boolean {
    return now - this.createdAt >= ROOM_TTL_MS;
  }

  remainingMs(now: number): number {
    return Math.max(0, this.createdAt + ROOM_TTL_MS - now);
  }

  join(role: Role, now: number): JoinRefusal | null {
    if (this.expired(now)) return "expired";
    if (this.peers.has(role)) return "role_taken";
    this.peers.add(role);
    return null;
  }

  leave(role: Role): void {
    this.peers.delete(role);
  }

  has(role: Role): boolean {
    return this.peers.has(role);
  }

  /** Whether a message from `role` may be forwarded to the other peer. */
  forward(role: Role, sizeBytes: number, now: number): ForwardRefusal | null {
    if (this.expired(now)) return "expired";
    if (sizeBytes > MAX_MESSAGE_BYTES) return "too_large";
    if (this.sent[role] >= MAX_MESSAGES_PER_PEER) return "too_many";
    if (!this.peers.has(otherRole(role))) return "no_peer";
    this.sent[role]++;
    return null;
  }
}
