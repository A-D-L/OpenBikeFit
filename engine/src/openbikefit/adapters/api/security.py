"""Local API security (ARCHITECTURE.md §11).

- Listens on 127.0.0.1 only (bootstrap).
- Session secret from the Tauri shell: ``Authorization: Bearer <secret>`` on REST, and the
  ``token.<secret>`` WebSocket sub-protocol (browsers cannot set headers on WebSockets).
- ``Host`` and ``Origin`` are checked against allow-lists (protection against DNS rebinding).
- Videos are served through short-lived tickets bound to one capture, so the secret never
  appears in a URL.
"""

from __future__ import annotations

import hmac
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost"})
ALLOWED_ORIGINS = frozenset(
    {
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
        "http://localhost:1420",  # Vite dev server of apps/desktop
        "http://127.0.0.1:1420",
    }
)
WS_PROTOCOL = "obf.v1"
WS_TOKEN_PREFIX = "token."
TICKET_TTL_S = 600
SECRET_BYTES = 32


def new_secret() -> str:
    return secrets.token_urlsafe(SECRET_BYTES)


def host_allowed(host_header: str | None) -> bool:
    if not host_header:
        return False
    host = host_header.rsplit(":", 1)[0] if not host_header.startswith("[") else host_header
    return host in ALLOWED_HOSTS


def origin_allowed(origin: str | None, extra: frozenset[str] = frozenset()) -> bool:
    """No Origin header (non-browser client such as the shell) is allowed: the token still is."""
    return origin is None or origin in ALLOWED_ORIGINS or origin in extra


def bearer_ok(authorization: str | None, secret: str) -> bool:
    if not authorization or not authorization.startswith("Bearer "):
        return False
    return hmac.compare_digest(authorization.removeprefix("Bearer ").strip(), secret)


def ws_token_ok(protocols: list[str], secret: str) -> bool:
    tokens = [p.removeprefix(WS_TOKEN_PREFIX) for p in protocols if p.startswith(WS_TOKEN_PREFIX)]
    return any(hmac.compare_digest(t, secret) for t in tokens) and WS_PROTOCOL in protocols


@dataclass(frozen=True, slots=True)
class Ticket:
    capture_id: str
    expires_at: float


class TicketBook:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._tickets: dict[str, Ticket] = {}
        self._lock = threading.Lock()

    def issue(self, capture_id: str) -> str:
        token = secrets.token_urlsafe(24)
        with self._lock:
            now = self._clock()
            self._tickets = {k: t for k, t in self._tickets.items() if t.expires_at > now}
            self._tickets[token] = Ticket(capture_id, now + TICKET_TTL_S)
        return token

    def check(self, token: str, capture_id: str) -> bool:
        with self._lock:
            ticket = self._tickets.get(token)
            return (
                ticket is not None
                and ticket.capture_id == capture_id
                and ticket.expires_at > self._clock()
            )
