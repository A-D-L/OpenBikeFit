// Pairing with the engine through the relay (ARCHITECTURE.md §12).
//
// The QR code opens https://<host>/v1/camera/#room=<id>&key=<k>&relay=<wss url>. Everything is
// after the "#": browsers never send the fragment to any server. The key (AES-GCM, 256 bits)
// encrypts the offer and the answer, so the relay cannot swap the DTLS fingerprint in the SDP.

export const PROTOCOL_VERSION = 1;
const KEY_BYTES = 32;
const IV_BYTES = 12;
const ROOM_PATTERN = /^[A-Za-z0-9_-]{22}$/;

export interface PairingParams {
  room: string;
  key: Uint8Array;
  relay: URL;
}

export class PairingError extends Error {
  constructor(readonly code: "missing" | "bad_room" | "bad_key" | "bad_relay") {
    super(code);
    this.name = "PairingError";
  }
}

export function toBase64url(bytes: Uint8Array): string {
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function fromBase64url(text: string): Uint8Array {
  if (!/^[A-Za-z0-9_-]*$/.test(text)) throw new Error("not base64url");
  const padded = text.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(text.length / 4) * 4, "=");
  const binary = atob(padded);
  return Uint8Array.from(binary, (c) => c.charCodeAt(0));
}

/** Read and validate the pairing parameters from `location.hash`. */
export function parseFragment(hash: string): PairingParams {
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  const room = params.get("room");
  const key = params.get("key");
  const relay = params.get("relay");
  if (!room || !key || !relay) throw new PairingError("missing");
  if (!ROOM_PATTERN.test(room)) throw new PairingError("bad_room");
  let keyBytes: Uint8Array;
  try {
    keyBytes = fromBase64url(key);
  } catch {
    throw new PairingError("bad_key");
  }
  if (keyBytes.length !== KEY_BYTES) throw new PairingError("bad_key");
  let relayUrl: URL;
  try {
    relayUrl = new URL(relay);
  } catch {
    throw new PairingError("bad_relay");
  }
  // Signalling must be encrypted in transit too, except on a developer's own machine.
  const local = relayUrl.hostname === "localhost" || relayUrl.hostname === "127.0.0.1";
  if (relayUrl.protocol !== "wss:" && !(local && relayUrl.protocol === "ws:")) {
    throw new PairingError("bad_relay");
  }
  return { room, key: keyBytes, relay: relayUrl };
}

/** WebSocket URL of the room for the camera role. */
export function roomSocketUrl(p: PairingParams): string {
  const url = new URL(`v1/rooms/${p.room}/ws`, p.relay.href.endsWith("/") ? p.relay : `${p.relay.href}/`);
  url.searchParams.set("role", "camera");
  return url.href;
}

export interface SignalMessage {
  v: number;
  type: "offer" | "answer";
  sdp: string;
}

export async function importKey(raw: Uint8Array): Promise<CryptoKey> {
  return crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt"]);
}

/** Encrypt a signalling message: base64url(iv | ciphertext+tag). The room id is bound as AAD. */
export async function seal(key: CryptoKey, room: string, message: SignalMessage): Promise<string> {
  const iv = crypto.getRandomValues(new Uint8Array(IV_BYTES));
  const plain = new TextEncoder().encode(JSON.stringify(message));
  const additionalData = new TextEncoder().encode(room);
  const cipher = new Uint8Array(
    await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData }, key, plain),
  );
  const out = new Uint8Array(IV_BYTES + cipher.length);
  out.set(iv);
  out.set(cipher, IV_BYTES);
  return toBase64url(out);
}

/** Decrypt and check a signalling message; throws if it was tampered with. */
export async function open(key: CryptoKey, room: string, sealed: string): Promise<SignalMessage> {
  const bytes = fromBase64url(sealed);
  const iv = bytes.slice(0, IV_BYTES);
  const additionalData = new TextEncoder().encode(room);
  const plain = await crypto.subtle.decrypt(
    { name: "AES-GCM", iv, additionalData },
    key,
    bytes.slice(IV_BYTES),
  );
  const message = JSON.parse(new TextDecoder().decode(plain)) as Partial<SignalMessage>;
  if (
    typeof message.v !== "number" ||
    (message.type !== "offer" && message.type !== "answer") ||
    typeof message.sdp !== "string"
  ) {
    throw new Error("malformed signalling message");
  }
  // The engine accepts the current and the previous protocol version (§11); so does the page.
  if (message.v < PROTOCOL_VERSION - 1 || message.v > PROTOCOL_VERSION) {
    throw new Error(`unsupported protocol version ${message.v}`);
  }
  return message as SignalMessage;
}
