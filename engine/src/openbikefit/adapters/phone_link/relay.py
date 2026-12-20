"""Client of the pairing relay (``services/relay``): rooms and the URLs built around them."""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass

from openbikefit.adapters.phone_link.crypto import b64url

ROOM_PATTERN = re.compile(r"^[A-Za-z0-9_-]{22}$")
HTTP_TIMEOUT_S = 10.0


class RelayError(RuntimeError):
    """The relay could not be reached or answered something unexpected."""


@dataclass(frozen=True, slots=True)
class RelayConfig:
    relay_url: str  # https://… (or http://localhost… in development)
    camera_page_url: str  # https://…/v1/camera/

    def __post_init__(self) -> None:
        for url in (self.relay_url, self.camera_page_url):
            parts = urllib.parse.urlsplit(url)
            local = parts.hostname in ("localhost", "127.0.0.1")
            if parts.scheme != "https" and not (local and parts.scheme == "http"):
                raise ValueError(f"{url!r}: HTTPS is required outside this computer")

    @property
    def socket_base(self) -> str:
        """``wss://`` (or ``ws://`` locally) form of the relay URL."""
        parts = urllib.parse.urlsplit(self.relay_url)
        scheme = "wss" if parts.scheme == "https" else "ws"
        return urllib.parse.urlunsplit((scheme, parts.netloc, parts.path.rstrip("/"), "", ""))

    def room_socket(self, room: str, role: str) -> str:
        return f"{self.socket_base}/v1/rooms/{room}/ws?role={role}"

    def camera_link(self, room: str, key: bytes) -> str:
        """What the QR code holds; everything secret is after ``#`` (never sent to a server)."""
        fragment = urllib.parse.urlencode(
            {"room": room, "key": b64url(key), "relay": self.socket_base}
        )
        return f"{self.camera_page_url}#{fragment}"


@dataclass(frozen=True, slots=True)
class Room:
    id: str
    expires_in_s: float


def create_room(config: RelayConfig, timeout_s: float = HTTP_TIMEOUT_S) -> Room:
    """``POST /v1/rooms`` (blocking: call it from a worker thread)."""
    request = urllib.request.Request(
        f"{config.relay_url.rstrip('/')}/v1/rooms",
        method="POST",
        headers={"accept": "application/json", "user-agent": "openbikefit-engine"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            body: object = json.loads(response.read())
    except (OSError, ValueError) as e:
        raise RelayError(f"relay unreachable: {e}") from e
    if not isinstance(body, dict):
        raise RelayError("unexpected relay answer")
    data: dict[str, object] = {str(k): v for k, v in body.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    room, ttl = data.get("room"), data.get("expires_in_s")
    if not isinstance(room, str) or not ROOM_PATTERN.match(room):
        raise RelayError("unexpected room id")
    if not isinstance(ttl, int | float) or ttl <= 0:
        raise RelayError("unexpected room lifetime")
    return Room(room, float(ttl))
