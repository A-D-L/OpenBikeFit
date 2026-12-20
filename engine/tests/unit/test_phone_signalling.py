"""Phone link pieces that need no network: signalling encryption, relay URLs, simulated phone."""

import json

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from openbikefit.adapters.phone_link.crypto import (
    KEY_BYTES,
    SignalError,
    SignalMessage,
    b64url,
    from_b64url,
    new_key,
    open_sealed,
    seal,
)
from openbikefit.adapters.phone_link.relay import RelayConfig
from openbikefit.adapters.phone_link.simulated import SimulatedPairing
from openbikefit.application.ports import PairingState
from openbikefit.domain.errors import ConflictError

ROOM = "AAAAAAAAAAAAAAAAAAAAAA"
# Shared with apps/phone-camera/src/pairing.test.ts: the page must open what the engine seals.
VECTOR_KEY = bytes(range(32))
VECTOR_IV = bytes(range(100, 112))
VECTOR_MESSAGE = SignalMessage("answer", "v=0\r\no=- 1 1 IN IP4 0.0.0.0\r\n")
VECTOR = (
    "ZGVmZ2hpamtsbW5vMzmoREPYerxKGy-N-F9InCyxcW_5Tt9Q1LXcasGB03WktTKcIn2mKd3CWA7dC4TvUgusxxBk"
    "cQbK35yKnd3LqHXVbFUzpTKFgTAyJYz2iQmi"
)


def test_shared_vector() -> None:
    assert seal(VECTOR_KEY, ROOM, VECTOR_MESSAGE, VECTOR_IV) == VECTOR
    assert open_sealed(VECTOR_KEY, ROOM, VECTOR) == VECTOR_MESSAGE


def test_opens_what_the_page_seals() -> None:
    # Same construction as pairing.ts: JSON.stringify({v, type, sdp}), room as AAD.
    key, iv = new_key(), bytes(12)
    plain = json.dumps({"v": 1, "type": "offer", "sdp": "v=0"}).encode()
    sealed = b64url(iv + AESGCM(key).encrypt(iv, plain, ROOM.encode()))
    assert open_sealed(key, ROOM, sealed) == SignalMessage("offer", "v=0")


def test_tampering_another_room_or_key_is_refused() -> None:
    key = new_key()
    assert len(key) == KEY_BYTES
    sealed = seal(key, ROOM, SignalMessage("offer", "x"))
    raw = bytearray(from_b64url(sealed))
    raw[-1] ^= 1
    for bad_key, room, text in (
        (key, ROOM, b64url(bytes(raw))),
        (key, "BBBBBBBBBBBBBBBBBBBBBB", sealed),
        (new_key(), ROOM, sealed),
        (key, ROOM, "AAAA"),
        (key, ROOM, "not base64!"),
    ):
        with pytest.raises(SignalError):
            open_sealed(bad_key, room, text)


@pytest.mark.parametrize(
    "payload",
    [
        {"v": 2, "type": "offer", "sdp": ""},
        {"v": 1, "type": "bye", "sdp": ""},
        {"v": 1, "type": "offer"},
        [1, 2],
    ],
)
def test_malformed_or_future_messages_are_refused(payload: object) -> None:
    key, iv = new_key(), bytes(12)
    sealed = b64url(iv + AESGCM(key).encrypt(iv, json.dumps(payload).encode(), ROOM.encode()))
    with pytest.raises(SignalError):
        open_sealed(key, ROOM, sealed)


def test_previous_protocol_version_is_accepted() -> None:
    key = new_key()
    message = SignalMessage("offer", "v=0", v=0)
    assert open_sealed(key, ROOM, seal(key, ROOM, message)) == message


def test_relay_urls() -> None:
    config = RelayConfig("https://relay.example/", "https://cam.example/v1/camera/")
    assert config.socket_base == "wss://relay.example"
    assert config.room_socket(ROOM, "host") == f"wss://relay.example/v1/rooms/{ROOM}/ws?role=host"
    link = config.camera_link(ROOM, bytes(32))
    page, fragment = link.split("#")
    assert page == "https://cam.example/v1/camera/"
    assert fragment == f"room={ROOM}&key={'A' * 43}&relay=wss%3A%2F%2Frelay.example"
    assert RelayConfig("http://localhost:8787", "http://127.0.0.1:5173/").socket_base == (
        "ws://localhost:8787"
    )


def test_relay_requires_https_off_this_computer() -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        RelayConfig("http://relay.example", "https://cam.example/")
    with pytest.raises(ValueError, match="HTTPS"):
        RelayConfig("https://relay.example", "http://cam.example/")


def test_simulated_phone_connects_after_a_moment() -> None:
    now = [0.0]
    pairing = SimulatedPairing(connect_after_s=1.0, clock=lambda: now[0], wall=lambda: 1000.0)
    assert pairing.status().state is PairingState.IDLE
    with pytest.raises(ConflictError):
        pairing.source()
    waiting = pairing.start()
    assert waiting.state is PairingState.WAITING
    assert waiting.ticket is not None
    assert waiting.ticket.expires_at == 1300.0
    now[0] = 1.0
    connected = pairing.status()
    assert connected.state is PairingState.CONNECTED
    assert connected.width
    assert connected.height
    source = pairing.source()
    frame = next(iter(source.frames()))
    assert frame.width == connected.width
    source.close()
    assert pairing.stop().state is PairingState.CLOSED
