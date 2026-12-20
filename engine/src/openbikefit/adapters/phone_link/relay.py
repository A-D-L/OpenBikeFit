"""Signalling through public Nostr relays: the pairing link and a channel over several relays.

No server of ours and no account (ARCHITECTURE.md §12, D5). The camera page is static
(GitHub Pages); the offer and the answer travel as sealed ephemeral events through a few public
relays at once, so that one relay down does not stop the pairing.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
import time
import urllib.parse
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from types import TracebackType

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

from openbikefit.adapters.phone_link import nostr
from openbikefit.adapters.phone_link.crypto import b64url

log = logging.getLogger(__name__)

ROOM_BYTES = 16  # 22 base64url characters, random: relays cannot link two pairings
PAIRING_TTL_S = 300.0
OPEN_TIMEOUT_S = 8.0
SINCE_SLACK_S = 60  # tolerate clocks a minute apart
SUBSCRIPTION = "obf"
INBOX_POLL_S = 1.0

# Public relays that accept and forward ephemeral events without an account (probed 2026-12).
DEFAULT_RELAYS = (
    "wss://relay.damus.io",
    "wss://nos.lol",
    "wss://relay.primal.net",
    "wss://nostr.mom",
)
DEFAULT_CAMERA_PAGE = "https://a-d-l.github.io/OpenBikeFit/v1/camera/"


class RelayError(RuntimeError):
    """No relay could be reached."""


def _secure(url: str, schemes: tuple[str, str]) -> bool:
    """``schemes[0]`` (https / wss) anywhere; ``schemes[1]`` (http / ws) on this computer."""
    parts = urllib.parse.urlsplit(url)
    local = parts.hostname in ("localhost", "127.0.0.1")
    return parts.scheme == schemes[0] or (local and parts.scheme == schemes[1])


@dataclass(frozen=True, slots=True)
class PairingConfig:
    camera_page_url: str = DEFAULT_CAMERA_PAGE
    relays: tuple[str, ...] = DEFAULT_RELAYS
    ttl_s: float = PAIRING_TTL_S

    def __post_init__(self) -> None:
        if not _secure(self.camera_page_url, ("https", "http")):
            raise ValueError(f"{self.camera_page_url!r}: HTTPS is required outside this computer")
        if not self.relays:
            raise ValueError("at least one relay is needed")
        for relay in self.relays:
            if not _secure(relay, ("wss", "ws")) or "," in relay:
                raise ValueError(f"{relay!r}: a relay must be a wss:// address")

    def camera_link(self, room: str, key: bytes) -> str:
        """What the QR code holds; everything secret is after ``#`` (never sent to a server)."""
        fragment = urllib.parse.urlencode(
            {"room": room, "key": b64url(key), "relays": ",".join(self.relays)}
        )
        return f"{self.camera_page_url}#{fragment}"


def new_room() -> str:
    return b64url(secrets.token_bytes(ROOM_BYTES))


@dataclass
class NostrChannel:
    """Publish to and listen on every reachable relay of a room, as one channel.

    Use as ``async with NostrChannel(...) as channel``; then ``send`` sealed messages and
    iterate ``messages()``. Events are deduplicated (each relay forwards the same event) and our
    own events are skipped.
    """

    relays: tuple[str, ...]
    room: str
    identity: nostr.Identity = field(default_factory=nostr.Identity.new)
    _sockets: list[ClientConnection] = field(default_factory=lambda: [])
    _inbox: asyncio.Queue[nostr.Incoming] = field(default_factory=asyncio.Queue[nostr.Incoming])
    _readers: list[asyncio.Task[None]] = field(default_factory=lambda: [])
    _seen: set[str] = field(default_factory=set[str])

    async def __aenter__(self) -> NostrChannel:
        opened = await asyncio.gather(*(self._open(r) for r in self.relays))
        self._sockets = [ws for ws in opened if ws is not None]
        if not self._sockets:
            raise RelayError("no pairing relay could be reached")
        self._readers = [asyncio.ensure_future(self._read(ws)) for ws in self._sockets]
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        for task in self._readers:
            task.cancel()
        await asyncio.gather(*self._readers, return_exceptions=True)
        for ws in self._sockets:
            with contextlib.suppress(Exception):
                await ws.close()

    async def _open(self, url: str) -> ClientConnection | None:
        try:
            ws = await connect(url, open_timeout=OPEN_TIMEOUT_S, max_size=nostr.MAX_MESSAGE_BYTES)
            since = int(time.time()) - SINCE_SLACK_S
            await ws.send(json.dumps(["REQ", SUBSCRIPTION, nostr.subscription(self.room, since)]))
            return ws
        except (OSError, TimeoutError, WebSocketException) as e:
            log.info("pairing relay %s unreachable: %s", url, e)
            return None

    async def _read(self, ws: ClientConnection) -> None:
        with contextlib.suppress(WebSocketException, OSError):
            async for raw in ws:
                incoming = nostr.parse(raw, SUBSCRIPTION, self.room)
                if incoming is None or incoming.pubkey == self.identity.pubkey:
                    continue
                if incoming.event_id in self._seen:
                    continue
                self._seen.add(incoming.event_id)
                self._inbox.put_nowait(incoming)

    async def send(self, content: str) -> None:
        payload = json.dumps(["EVENT", nostr.event(self.identity, self.room, content)])
        sent = 0
        for ws in self._sockets:
            with contextlib.suppress(WebSocketException, OSError):
                await ws.send(payload)
                sent += 1
        if not sent:
            raise RelayError("no pairing relay is reachable any more")

    async def messages(self) -> AsyncIterator[nostr.Incoming]:
        while True:
            if all(task.done() for task in self._readers) and self._inbox.empty():
                raise RelayError("every pairing relay closed the connection")
            try:
                yield await asyncio.wait_for(self._inbox.get(), timeout=INBOX_POLL_S)
            except TimeoutError:
                continue
