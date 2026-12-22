"""Phone link end to end: signalling through relays, encryption, WebRTC media, live pipeline."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from openbikefit.adapters.phone_link import webrtc
from openbikefit.adapters.phone_link.relay import PairingConfig
from openbikefit.adapters.phone_link.webrtc import WebRtcPairing
from openbikefit.application.ports import MotionState, PairingState
from openbikefit.domain.errors import PhoneNotConnectedError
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
            with pytest.raises(PhoneNotConnectedError):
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
                # FakeCamera sends the old page's message (no screen angle): still understood.
                later = [next(frames) for _ in range(30)]
                assert later[-1].up == camera.up
                assert pairing.status().motion is MotionState.OK
                assert pairing.status().roll_deg == pytest.approx(0.0)
            finally:
                camera.stop()
            # The phone hung up: the state says so and the reader is released.
            wait_for(lambda: pairing.status().state is PairingState.CLOSED)
            assert pairing.status().error == "phone_disconnected"
            assert list(source.frames()) == []
        finally:
            pairing.close()


def test_a_phone_that_sends_no_vertical_is_reported(caplog: pytest.LogCaptureFixture) -> None:
    # Issue #46: motion refused or unavailable on the phone. The page says why; the engine says
    # the vertical is missing, so the computer can tell the rider too.
    with running_relay() as relay:
        pairing = WebRtcPairing(PairingConfig(PAGE, (relay,)), motion_grace_s=0.5)
        try:
            ticket = pairing.start().ticket
            assert ticket is not None
            camera = FakeCamera(ticket.url)
            camera.up = None
            camera.start()
            try:
                with caplog.at_level(logging.INFO, logger="openbikefit.adapters.phone_link"):
                    wait_for(lambda: pairing.status().state is PairingState.CONNECTED)
                    wait_for(lambda: pairing.status().motion is MotionState.MISSING)
                assert pairing.status().roll_deg is None
                assert "phone sensors channel open" in caplog.text
            finally:
                camera.stop()
            wait_for(lambda: pairing.status().state is PairingState.CLOSED)
            assert pairing.status().motion is None
        finally:
            pairing.close()


def test_the_phone_stays_connected_across_live_sessions() -> None:
    # Issue #44: stopping live mode, recording, changing page or asking for pairing again must
    # keep a working phone; only DELETE /pairing (stop) or the phone itself ends the link.
    with running_relay() as relay:
        pairing = WebRtcPairing(PairingConfig(PAGE, (relay,)))
        try:
            ticket = pairing.start().ticket
            assert ticket is not None
            camera = FakeCamera(ticket.url)
            camera.start()
            try:
                wait_for(lambda: pairing.status().width is not None)
                for _ in range(3):
                    source = pairing.source()
                    frames = source.frames()
                    assert [next(frames).frame_id, next(frames).frame_id]
                    source.close()
                    assert pairing.status().state is PairingState.CONNECTED
                again = pairing.start()
                assert again.state is PairingState.CONNECTED
                assert again.width == 640
                source = pairing.source()
                assert next(source.frames()).image.shape == (480, 640, 3)
                source.close()
                stopped = pairing.stop()
                assert stopped.state is PairingState.CLOSED
                assert stopped.error is None  # the user's choice, not a failure
            finally:
                camera.stop()
        finally:
            pairing.close()


def test_an_unexpected_negotiation_error_fails_the_pairing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(_sdp: str) -> str:
        raise ValueError("unexpected SDP")

    monkeypatch.setattr(webrtc, "with_bitrate_floor", broken)
    with running_relay() as relay, caplog.at_level("WARNING", logger=webrtc.__name__):
        pairing = WebRtcPairing(PairingConfig(PAGE, (relay,)))
        try:
            ticket = pairing.start().ticket
            assert ticket is not None
            camera = FakeCamera(ticket.url)
            camera.start()
            try:
                wait_for(lambda: pairing.status().state is PairingState.FAILED)
                assert pairing.status().error == "connection_failed"
            finally:
                camera.stop()
        finally:
            pairing.close()
    assert any("unexpected SDP" in r.getMessage() for r in caplog.records)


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
    assert started["motion"] is None
    assert started["url"].startswith("https://")
    rows = started["qr"]
    assert len(rows) >= 21
    assert all(len(r) == len(rows) and set(r) <= {"0", "1"} for r in rows)

    wait_for(lambda: client.get("/pairing", headers=AUTH).json()["state"] == "connected", 5)
    connected = client.get("/pairing", headers=AUTH).json()
    assert connected["qr"] is None
    assert connected["url"] is None
    assert (connected["motion"], connected["roll_deg"]) == ("ok", 0.0)  # issue #46
    live = client.post("/live/start", headers=AUTH, json={"source": "phone"}).json()
    assert live["running"]
    assert live["source"] == "phone"

    # Stopping live mode keeps the phone; so does asking for pairing again (issue #44).
    assert not client.post("/live/stop", headers=AUTH).json()["running"]
    assert client.get("/pairing", headers=AUTH).json()["state"] == "connected"
    kept = client.post("/pairing", headers=AUTH).json()
    assert kept["state"] == "connected"
    assert kept["qr"] is None  # no stale code shown for a connected phone
    again = client.post("/live/start", headers=AUTH, json={"source": "phone"}).json()
    assert again["running"]

    stopped = client.delete("/pairing", headers=AUTH).json()
    assert stopped["state"] == "closed"
    assert stopped["error"] is None
    assert stopped["motion"] is None
    assert not client.get("/live", headers=AUTH).json()["running"]
    lost = client.post("/live/start", headers=AUTH, json={"source": "phone"})
    assert lost.status_code == 409
    assert lost.json()["code"] == "phone_not_connected"
