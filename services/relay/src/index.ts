// Cloudflare Worker: pairing relay (signalling only; media goes directly over the LAN).
//
//   POST /v1/rooms                        -> 201 { room, expires_in_s }
//   GET  /v1/rooms/:room/ws?role=host|camera  (WebSocket upgrade)
//
// Messages are opaque strings (encrypted end to end by the peers). Each room is a Durable Object,
// so both peers reach the same instance; it closes itself when the room expires.
import {
  isRole,
  isRoomId,
  newRoomId,
  otherRole,
  ROOM_TTL_MS,
  RoomState,
  type Role,
} from "./room";

export interface Env {
  ROOMS: DurableObjectNamespace;
}

const JSON_HEADERS = { "content-type": "application/json", "cache-control": "no-store" };
const CLOSE_POLICY = 1008;
const CLOSE_EXPIRED = 4000;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: JSON_HEADERS });
}

function problem(status: number, code: string): Response {
  return json({ type: "about:blank", title: code, status, code }, status);
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (request.method === "POST" && url.pathname === "/v1/rooms") {
      const room = newRoomId((b) => crypto.getRandomValues(b));
      const stub = env.ROOMS.get(env.ROOMS.idFromName(room));
      await stub.fetch("https://room/init", { method: "POST" });
      return json({ room, expires_in_s: ROOM_TTL_MS / 1000 }, 201);
    }
    const match = /^\/v1\/rooms\/([^/]+)\/ws$/.exec(url.pathname);
    if (match?.[1] && request.method === "GET") {
      const room = match[1];
      if (!isRoomId(room)) return problem(404, "unknown_room");
      if (request.headers.get("Upgrade") !== "websocket") return problem(426, "websocket_required");
      if (!isRole(url.searchParams.get("role"))) return problem(400, "bad_role");
      return env.ROOMS.get(env.ROOMS.idFromName(room)).fetch(request);
    }
    if (url.pathname === "/health") return json({ status: "ok" });
    return problem(404, "not_found");
  },
} satisfies ExportedHandler<Env>;

/** One pairing room. */
export class Room implements DurableObject {
  private room: RoomState | null = null;
  private readonly sockets = new Map<Role, WebSocket>();

  constructor(private readonly ctx: DurableObjectState) {}

  async fetch(request: Request): Promise<Response> {
    const now = Date.now();
    const url = new URL(request.url);
    if (url.pathname === "/init") {
      this.room = new RoomState(now);
      await this.ctx.storage.setAlarm(now + ROOM_TTL_MS);
      return new Response(null, { status: 204 });
    }
    const role = url.searchParams.get("role");
    if (!this.room || !isRole(role)) return problem(404, "unknown_room");
    const refusal = this.room.join(role, now);
    if (refusal) return problem(refusal === "expired" ? 410 : 409, refusal);

    const pair = new WebSocketPair();
    const [client, server] = [pair[0], pair[1]];
    server.accept();
    this.sockets.set(role, server);
    this.notify(otherRole(role), { type: "peer.joined", role });
    if (this.room.has(otherRole(role))) this.notify(role, { type: "peer.joined", role: otherRole(role) });

    server.addEventListener("message", (event) => {
      const data: unknown = event.data;
      if (typeof data === "string" || data instanceof ArrayBuffer) this.onMessage(role, data);
    });
    server.addEventListener("close", () => {
      this.room?.leave(role);
      this.sockets.delete(role);
      this.notify(otherRole(role), { type: "peer.left", role });
    });
    return new Response(null, { status: 101, webSocket: client });
  }

  async alarm(): Promise<void> {
    for (const socket of this.sockets.values()) socket.close(CLOSE_EXPIRED, "expired");
    this.sockets.clear();
    this.room = null;
    await this.ctx.storage.deleteAll();
  }

  private onMessage(role: Role, data: string | ArrayBuffer): void {
    const room = this.room;
    const sender = this.sockets.get(role);
    if (!room || !sender) return;
    if (typeof data !== "string") {
      sender.close(CLOSE_POLICY, "text_only");
      return;
    }
    const refusal = room.forward(role, new TextEncoder().encode(data).length, Date.now());
    if (refusal === "no_peer") {
      this.notify(role, { type: "error", code: refusal });
      return;
    }
    if (refusal) {
      sender.close(CLOSE_POLICY, refusal);
      return;
    }
    this.sockets.get(otherRole(role))?.send(JSON.stringify({ type: "relay", data }));
  }

  private notify(role: Role, message: Record<string, string>): void {
    this.sockets.get(role)?.send(JSON.stringify(message));
  }
}

