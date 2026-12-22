"""Phone link end to end: signalling through relays, encryption, WebRTC media, live pipeline."""

from __future__ import annotations

import time
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from openbikefit.adapters.phone_link.relay import PairingConfig
from openbikefit.adapters.phone_link.webrtc import WebRtcPairing
from openbikefit.application.ports import PairingState
from openbikefit.domain.errors import ConflictError
from phone_fakes import FakeCamera, running_relay

PAGE = "http://localhost:5173/v1/camera/"
DEAD_RELAY = "ws://127.0.0.1:9"  # nothing listens: the pairing must not depend on it

pytestmark = pytest.mark.integration

AUTH = {"Authorization": "Bearer test-secret"}


def wait_for(check: Callable[[], bool], timeout_s: float = 20.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not check():
        if time.monotonic() > deadline:
            raise TimeoutError("condition not met in time")
        time.sleep(0.05)


def test_phone_streams_to_the_engine() -> None:
    with running_relay() as relay_a, running_relay() as relay_b:
        pairing = WebRtcPairing(PairingConfig(PAGE, (DEAD_RELAY, relay_a, relay_b)))
        try:
            status = pairing.start()
            assert status.state is PairingState.WAITING
            assert status.ticket is not None
            assert status.ticket.url.startswith("http://localhost:5173/v1/camera/#room=")
            with pytest.raises(ConflictError):
                pairing.source()

            camera = FakeCamera(status.ticket.url)
            camera.start()
            try:
                wait_for(lambda: pairing.status().state is PairingState.CONNECTED)
                wait_for(lambda: pairing.status().width is not None)
                assert (pairing.status().width, pairing.status().height) == (640, 480)

                source = pairing.source()
                frames = source.frames()
                first, second = next(frames), next(frames)
                assert first.image.shape == (480, 640, 3)
                assert second.ts_source > first.ts_source  # RTP clock, not the engine's
                assert second.frame_id > first.frame_id
                # The phone's vertical arrives over its data channel and rides on the frames.
                later = [next(frames) for _ in range(30)]
                assert later[-1].up == camera.up
            finally:
                camera.stop()
            # The phone hung up: the state says so and the reader is released.
            wait_for(lambda: pairing.status().state is PairingState.CLOSED)
            assert list(source.frames()) == []
        finally:
            pairing.close()


def test_a_message_sealed_with_another_key_is_ignored() -> None:
    with running_relay() as relay:
        pairing = WebRtcPairing(PairingConfig(PAGE, (relay,)))
        try:
            ticket = pairing.start().ticket
            assert ticket is not None
            intruder = FakeCamera(ticket.url)
            intruder.key = bytes(32)  # someone without the QR code
            intruder.start()
            camera = FakeCamera(ticket.url)
            try:
                time.sleep(1.0)
                assert pairing.status().state is PairingState.WAITING
                camera.start()
                wait_for(lambda: pairing.status().state is PairingState.CONNECTED)
                assert not intruder.connected.is_set()
            finally:
                intruder.stop()
                camera.stop()
        finally:
            pairing.close()


def test_unreachable_relays() -> None:
    pairing = WebRtcPairing(PairingConfig(PAGE, (DEAD_RELAY,)))
    try:
        assert pairing.start().state is PairingState.WAITING
        wait_for(lambda: pairing.status().state is PairingState.FAILED)
        assert pairing.status().error == "relay_unreachable"
    finally:
        pairing.close()


def test_pairing_api_with_the_simulated_phone(client: TestClient) -> None:
    assert client.get("/pairing", headers=AUTH).json()["state"] == "idle"
    started = client.post("/pairing", headers=AUTH).json()
    assert started["state"] == "waiting"
    assert started["url"].startswith("https://")
    rows = started["qr"]
    assert len(rows) >= 21
    assert all(len(r) == len(rows) and set(r) <= {"0", "1"} for r in rows)

    wait_for(lambda: client.get("/pairing", headers=AUTH).json()["state"] == "connected", 5)
    connected = client.get("/pairing", headers=AUTH).json()
    assert connected["qr"] is None
    assert connected["url"] is None
    live = client.post("/live/start", headers=AUTH, json={"source": "phone"}).json()
    assert live["running"]
    assert live["source"] == "phone"

    stopped = client.delete("/pairing", headers=AUTH).json()
    assert stopped["state"] == "closed"
    assert not client.get("/live", headers=AUTH).json()["running"]
