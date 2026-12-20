// Pairing messages over public Nostr relays: no account, no server of our own (§12, D5).
//
// Same protocol as engine/src/openbikefit/adapters/phone_link/nostr.py and relay.py: ephemeral
// events (relays forward them without storing them) tagged with the random room id, whose
// content is the AES-GCM sealed offer or answer. Events are signed with BIP340 Schnorr
// signatures on secp256k1, with a throwaway key pair per pairing. The arithmetic is the BIP340
// reference algorithm on BigInt, checked against the official test vectors (nostr.test.ts).

export const PAIRING_KIND = 21847;
const ROOM_TAG = "t";
const SUBSCRIPTION = "obf";
const MAX_MESSAGE_BYTES = 64 * 1024;
const OPEN_TIMEOUT_MS = 8000;
const SINCE_SLACK_S = 60;

const P = 0xfffffffffffffffffffffffffffffffffffffffffffffffffffffffefffffc2fn;
const N = 0xfffffffffffffffffffffffffffffffebaaedce6af48a03bbfd25e8cd0364141n;
type Point = readonly [bigint, bigint] | null; // null: the point at infinity
const G: Point = [
  0x79be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798n,
  0x483ada7726a3c4655da4fbfc0e1108a8fd17b448a68554199c47d08ffb10d4b8n,
];

function mod(a: bigint, m: bigint = P): bigint {
  const r = a % m;
  return r >= 0n ? r : r + m;
}

function modPow(base: bigint, exponent: bigint, m: bigint): bigint {
  let result = 1n;
  let b = mod(base, m);
  let e = exponent;
  while (e > 0n) {
    if (e & 1n) result = (result * b) % m;
    b = (b * b) % m;
    e >>= 1n;
  }
  return result;
}

function inverse(a: bigint): bigint {
  return modPow(a, P - 2n, P);
}

function add(a: Point, b: Point): Point {
  if (a === null) return b;
  if (b === null) return a;
  if (a[0] === b[0] && a[1] !== b[1]) return null;
  const lambda =
    a[0] === b[0]
      ? mod(3n * a[0] * a[0] * inverse(2n * a[1]))
      : mod((b[1] - a[1]) * inverse(b[0] - a[0]));
  const x = mod(lambda * lambda - a[0] - b[0]);
  return [x, mod(lambda * (a[0] - x) - a[1])];
}

function multiply(point: Point, scalar: bigint): Point {
  let result: Point = null;
  let addend = point;
  for (let i = 0n; i < 256n; i++) {
    if ((scalar >> i) & 1n) result = add(result, addend);
    addend = add(addend, addend);
  }
  return result;
}

export function toHex(bytes: Uint8Array): string {
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export function fromHex(hex: string): Uint8Array {
  if (!/^(?:[0-9a-fA-F]{2})*$/.test(hex)) throw new Error("not hex");
  return Uint8Array.from(hex.match(/../g) ?? [], (h) => parseInt(h, 16));
}

function toBig(bytes: Uint8Array): bigint {
  return bytes.length === 0 ? 0n : BigInt(`0x${toHex(bytes)}`);
}

function to32(n: bigint): Uint8Array {
  return fromHex(n.toString(16).padStart(64, "0"));
}

function xOnly(point: Point): Uint8Array {
  if (point === null) throw new Error("point at infinity");
  return to32(point[0]);
}

function concat(...parts: Uint8Array[]): Uint8Array {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let offset = 0;
  for (const p of parts) {
    out.set(p, offset);
    offset += p.length;
  }
  return out;
}

async function sha256(...parts: Uint8Array[]): Promise<Uint8Array> {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", concat(...parts)));
}

async function tagged(tag: string, ...parts: Uint8Array[]): Promise<Uint8Array> {
  const t = await sha256(new TextEncoder().encode(tag));
  return sha256(t, t, ...parts);
}

function secretScalar(secret: Uint8Array): bigint {
  const d = toBig(secret);
  if (secret.length !== 32 || d < 1n || d >= N) throw new Error("secret key out of range");
  return d;
}

/** x-only public key (32 bytes) of a 32-byte secret key. */
export function publicKey(secret: Uint8Array): Uint8Array {
  return xOnly(multiply(G, secretScalar(secret)));
}

/** BIP340 Schnorr signature (64 bytes); `aux` is only fixed by the tests. */
export async function sign(
  secret: Uint8Array,
  message: Uint8Array,
  aux: Uint8Array = crypto.getRandomValues(new Uint8Array(32)),
): Promise<Uint8Array> {
  const d0 = secretScalar(secret);
  const pub = multiply(G, d0);
  if (pub === null) throw new Error("bad key");
  const d = pub[1] % 2n === 0n ? d0 : N - d0;
  const t = to32(d ^ toBig(await tagged("BIP0340/aux", aux)));
  const k0 = mod(toBig(await tagged("BIP0340/nonce", t, xOnly(pub), message)), N);
  if (k0 === 0n) throw new Error("nonce is zero");
  const r = multiply(G, k0);
  if (r === null) throw new Error("bad nonce");
  const k = r[1] % 2n === 0n ? k0 : N - k0;
  const e = mod(toBig(await tagged("BIP0340/challenge", xOnly(r), xOnly(pub), message)), N);
  return concat(xOnly(r), to32(mod(k + e * d, N)));
}

export interface Identity {
  secret: Uint8Array;
  pubkey: string; // hex
}

export function identityFrom(secret: Uint8Array): Identity {
  return { secret, pubkey: toHex(publicKey(secret)) };
}

export function newIdentity(): Identity {
  for (;;) {
    const secret = crypto.getRandomValues(new Uint8Array(32));
    const d = toBig(secret);
    if (d >= 1n && d < N) return identityFrom(secret);
  }
}

export interface NostrEvent {
  id: string;
  pubkey: string;
  created_at: number;
  kind: number;
  tags: string[][];
  content: string;
  sig: string;
}

/** A signed ephemeral pairing event (NIP-01). */
export async function makeEvent(
  identity: Identity,
  room: string,
  content: string,
  createdAt: number = Math.floor(Date.now() / 1000),
  aux?: Uint8Array,
): Promise<NostrEvent> {
  const tags = [[ROOM_TAG, room]];
  const serial = JSON.stringify([0, identity.pubkey, createdAt, PAIRING_KIND, tags, content]);
  const id = await sha256(new TextEncoder().encode(serial));
  return {
    id: toHex(id),
    pubkey: identity.pubkey,
    created_at: createdAt,
    kind: PAIRING_KIND,
    tags,
    content,
    sig: toHex(await sign(identity.secret, id, aux)),
  };
}

export interface Incoming {
  pubkey: string;
  content: string;
  id: string;
}

/** A pairing event for `room` from a relay message; null for anything else. */
export function parseRelayMessage(raw: string, room: string): Incoming | null {
  if (raw.length > MAX_MESSAGE_BYTES) return null;
  let message: unknown;
  try {
    message = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!Array.isArray(message) || message.length !== 3) return null;
  const [kind, sub, ev] = message as [unknown, unknown, unknown];
  if (kind !== "EVENT" || sub !== SUBSCRIPTION || typeof ev !== "object" || ev === null) {
    return null;
  }
  const e = ev as Partial<NostrEvent>;
  if (e.kind !== PAIRING_KIND || !Array.isArray(e.tags)) return null;
  if (!e.tags.some((t) => Array.isArray(t) && t[0] === ROOM_TAG && t[1] === room)) return null;
  if (typeof e.pubkey !== "string" || typeof e.content !== "string" || typeof e.id !== "string") {
    return null;
  }
  return { pubkey: e.pubkey, content: e.content, id: e.id };
}

/** Publish to and listen on every reachable relay of a room, as one channel. */
export class NostrChannel {
  private sockets: WebSocket[] = [];
  private readonly seen = new Set<string>();
  readonly identity = newIdentity();

  constructor(
    private readonly relays: readonly string[],
    private readonly room: string,
    private readonly onMessage: (content: string) => void,
  ) {}

  /** Connect and subscribe; resolves with the number of relays reached. */
  async open(): Promise<number> {
    const opened = await Promise.all(this.relays.map((url) => this.connect(url)));
    this.sockets = opened.filter((ws): ws is WebSocket => ws !== null);
    return this.sockets.length;
  }

  private connect(url: string): Promise<WebSocket | null> {
    return new Promise((resolve) => {
      let ws: WebSocket;
      try {
        ws = new WebSocket(url);
      } catch {
        resolve(null);
        return;
      }
      const timer = setTimeout(() => {
        ws.close();
        resolve(null);
      }, OPEN_TIMEOUT_MS);
      ws.onopen = () => {
        clearTimeout(timer);
        const since = Math.floor(Date.now() / 1000) - SINCE_SLACK_S;
        const filter = { kinds: [PAIRING_KIND], [`#${ROOM_TAG}`]: [this.room], since };
        ws.send(JSON.stringify(["REQ", SUBSCRIPTION, filter]));
        resolve(ws);
      };
      ws.onerror = () => {
        clearTimeout(timer);
        resolve(null);
      };
      ws.onmessage = (event) => {
        const incoming = parseRelayMessage(String(event.data), this.room);
        if (!incoming || incoming.pubkey === this.identity.pubkey) return;
        if (this.seen.has(incoming.id)) return;
        this.seen.add(incoming.id);
        this.onMessage(incoming.content);
      };
    });
  }

  async send(content: string): Promise<void> {
    const payload = JSON.stringify(["EVENT", await makeEvent(this.identity, this.room, content)]);
    for (const ws of this.sockets) {
      if (ws.readyState === WebSocket.OPEN) ws.send(payload);
    }
  }

  close(): void {
    for (const ws of this.sockets) ws.close();
    this.sockets = [];
  }
}
