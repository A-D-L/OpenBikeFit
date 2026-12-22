"""Pairing messages over public Nostr relays: no account, no server of our own (§12, D5).

Nostr relays forward signed JSON events between clients that subscribe to them. We publish
*ephemeral* events (kinds 20000-29999: relays forward them and do not store them), tagged with
the pairing's random room id. Their content is the AES-GCM sealed offer or answer
(``crypto.py``), so a relay only ever sees noise; the key never leaves the QR code.

Nostr signs events with BIP340 Schnorr signatures on secp256k1. A fresh key pair is drawn for
every pairing (it identifies nothing). The arithmetic below is the BIP340 reference algorithm,
checked against the official test vectors; it only signs a handful of events per pairing.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from dataclasses import dataclass

# Ephemeral kind for OpenBikeFit pairing messages (NIP-01: 20000 <= kind < 30000).
PAIRING_KIND = 21_847
ROOM_TAG = "t"

# secp256k1 domain parameters.
P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
G = (
    0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
    0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8,
)

type Point = tuple[int, int] | None  # None is the point at infinity


def _add(a: Point, b: Point) -> Point:
    if a is None:
        return b
    if b is None:
        return a
    if a[0] == b[0] and a[1] != b[1]:
        return None
    if a == b:
        lam = 3 * a[0] * a[0] * pow(2 * a[1], P - 2, P) % P
    else:
        lam = (b[1] - a[1]) * pow(b[0] - a[0], P - 2, P) % P
    x = (lam * lam - a[0] - b[0]) % P
    return x, (lam * (a[0] - x) - a[1]) % P


def _mul(point: Point, scalar: int) -> Point:
    result: Point = None
    for i in range(256):
        if (scalar >> i) & 1:
            result = _add(result, point)
        point = _add(point, point)
    return result


def _tagged(tag: str, *parts: bytes) -> bytes:
    t = hashlib.sha256(tag.encode()).digest()
    return hashlib.sha256(t + t + b"".join(parts)).digest()


def _x(point: Point) -> bytes:
    assert point is not None
    return point[0].to_bytes(32, "big")


def public_key(secret: bytes) -> bytes:
    """x-only public key (32 bytes) of a 32-byte secret key."""
    d = int.from_bytes(secret, "big")
    if not 1 <= d < N:
        raise ValueError("secret key out of range")
    return _x(_mul(G, d))


def sign(secret: bytes, message: bytes, aux: bytes | None = None) -> bytes:
    """BIP340 Schnorr signature (64 bytes); ``aux`` is only fixed by the test vectors."""
    aux = aux if aux is not None else secrets.token_bytes(32)
    d0 = int.from_bytes(secret, "big")
    if not 1 <= d0 < N:
        raise ValueError("secret key out of range")
    pub = _mul(G, d0)
    assert pub is not None
    d = d0 if pub[1] % 2 == 0 else N - d0
    t = (d ^ int.from_bytes(_tagged("BIP0340/aux", aux), "big")).to_bytes(32, "big")
    k0 = int.from_bytes(_tagged("BIP0340/nonce", t, _x(pub), message), "big") % N
    if k0 == 0:
        raise ValueError("nonce is zero")  # probability 2^-256
    r = _mul(G, k0)
    assert r is not None
    k = k0 if r[1] % 2 == 0 else N - k0
    e = int.from_bytes(_tagged("BIP0340/challenge", _x(r), _x(pub), message), "big") % N
    return _x(r) + ((k + e * d) % N).to_bytes(32, "big")


@dataclass(frozen=True, slots=True)
class Identity:
    """A throwaway Nostr key pair, one per pairing."""

    secret: bytes
    pubkey: str  # hex

    @staticmethod
    def from_secret(secret: bytes) -> Identity:
        return Identity(secret, public_key(secret).hex())

    @staticmethod
    def new() -> Identity:
        while True:
            secret = secrets.token_bytes(32)
            if 1 <= int.from_bytes(secret, "big") < N:
                return Identity(secret, public_key(secret).hex())


def event(
    identity: Identity,
    room: str,
    content: str,
    created_at: int | None = None,
    aux: bytes | None = None,
) -> dict[str, object]:
    """A signed ephemeral pairing event (NIP-01); ``created_at`` and ``aux`` fixed by tests."""
    created = created_at if created_at is not None else int(time.time())
    tags = [[ROOM_TAG, room]]
    serial = json.dumps(
        [0, identity.pubkey, created, PAIRING_KIND, tags, content],
        separators=(",", ":"),
        ensure_ascii=False,
    )
    event_id = hashlib.sha256(serial.encode()).digest()
    return {
        "id": event_id.hex(),
        "pubkey": identity.pubkey,
        "created_at": created,
        "kind": PAIRING_KIND,
        "tags": tags,
        "content": content,
        "sig": sign(identity.secret, event_id, aux).hex(),
    }


def subscription(room: str, since: int) -> dict[str, object]:
    """Filter for the pairing events of one room."""
    return {"kinds": [PAIRING_KIND], f"#{ROOM_TAG}": [room], "since": since}


@dataclass(frozen=True, slots=True)
class Incoming:
    pubkey: str
    content: str
    event_id: str


MAX_MESSAGE_BYTES = 64 * 1024  # an SDP offer is a few kB: anything larger is not ours


def _event_of(raw: str | bytes, subscription_id: str) -> dict[str, object] | None:
    """The event of an ``["EVENT", subscription_id, event]`` relay message, else None."""
    if len(raw) > MAX_MESSAGE_BYTES:
        return None
    try:
        message: object = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(message, list) or len(message) != 3:  # pyright: ignore[reportUnknownArgumentType]
        return None
    kind, sub, ev = message  # pyright: ignore[reportUnknownVariableType]
    if kind != "EVENT" or sub != subscription_id or not isinstance(ev, dict):
        return None
    return {str(k): v for k, v in ev.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]


def parse(raw: str | bytes, subscription_id: str, room: str) -> Incoming | None:
    """A pairing event addressed to ``room`` from a relay message; None for anything else.

    Relays check signatures; the content is authenticated anyway by AES-GCM, so a forged or
    replayed event can only fail to open.
    """
    fields = _event_of(raw, subscription_id)
    if fields is None:
        return None
    pubkey, content, event_id, tags = (
        fields.get("pubkey"),
        fields.get("content"),
        fields.get("id"),
        fields.get("tags"),
    )
    ours = (
        fields.get("kind") == PAIRING_KIND and isinstance(tags, list) and [ROOM_TAG, room] in tags
    )
    if ours and isinstance(pubkey, str) and isinstance(content, str) and isinstance(event_id, str):
        return Incoming(pubkey, content, event_id)
    return None
