"""End-to-end encryption of the signalling messages (ARCHITECTURE.md §12).

Same format as ``apps/phone-camera/src/pairing.ts``: ``base64url(iv | ciphertext + tag)``,
AES-256-GCM, the room id as additional data. The key only travels in the QR code fragment, so
the relay can neither read the offer and answer nor swap the DTLS fingerprint they carry.
"""

from __future__ import annotations

import base64
import json
import secrets
from dataclasses import dataclass
from typing import Literal

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PROTOCOL_VERSION = 1
KEY_BYTES = 32
IV_BYTES = 12

SignalType = Literal["offer", "answer"]


class SignalError(ValueError):
    """A signalling message that is forged, corrupted, malformed or of an unknown version."""


@dataclass(frozen=True, slots=True)
class SignalMessage:
    type: SignalType
    sdp: str
    v: int = PROTOCOL_VERSION


def new_key() -> bytes:
    return secrets.token_bytes(KEY_BYTES)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def from_b64url(text: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError) as e:
        raise SignalError("not base64url") from e


def seal(key: bytes, room: str, message: SignalMessage, iv: bytes | None = None) -> str:
    """``iv`` is only given by tests (fixed vectors); it must never repeat for a key."""
    nonce = iv if iv is not None else secrets.token_bytes(IV_BYTES)
    plain = json.dumps(
        {"v": message.v, "type": message.type, "sdp": message.sdp}, separators=(",", ":")
    ).encode()
    return b64url(nonce + AESGCM(key).encrypt(nonce, plain, room.encode()))


def open_sealed(key: bytes, room: str, sealed: str) -> SignalMessage:
    raw = from_b64url(sealed)
    if len(raw) <= IV_BYTES:
        raise SignalError("message too short")
    try:
        plain = AESGCM(key).decrypt(raw[:IV_BYTES], raw[IV_BYTES:], room.encode())
    except InvalidTag as e:
        raise SignalError("authentication failed") from e
    try:
        data = json.loads(plain)
    except ValueError as e:
        raise SignalError("not JSON") from e
    if not isinstance(data, dict):
        raise SignalError("malformed message")
    fields: dict[str, object] = {str(k): v for k, v in data.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    version, kind, sdp = fields.get("v"), fields.get("type"), fields.get("sdp")
    if not isinstance(version, int) or not isinstance(sdp, str):
        raise SignalError("malformed message")
    if kind not in ("offer", "answer"):
        raise SignalError("malformed message")
    # The engine accepts the current and the previous protocol version (§11).
    if not PROTOCOL_VERSION - 1 <= version <= PROTOCOL_VERSION:
        raise SignalError(f"unsupported protocol version {version}")
    return SignalMessage(type=kind, sdp=sdp, v=version)
