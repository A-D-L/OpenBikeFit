"""Model installation and the live summary, through the API (simulated engine)."""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openbikefit.adapters.api.hub import Hub
from openbikefit.adapters.api.models import ModelInstaller, Progress
from openbikefit.adapters.api.schemas import EventMessage
from openbikefit.adapters.api.security import WS_PROTOCOL
from openbikefit.domain.errors import ConflictError, NotFoundError

SECRET = "test-secret"  # same as conftest.py
AUTH = {"Authorization": f"Bearer {SECRET}"}
WS = [WS_PROTOCOL, f"token.{SECRET}"]


def collect(hub: Hub[EventMessage]) -> list[Any]:
    got: list[Any] = []
    hub.publish = got.append  # type: ignore[method-assign]
    return got


def test_installer_reports_progress_then_done() -> None:
    events: Hub[EventMessage] = Hub()
    got = collect(events)
    release = threading.Event()

    def install(model_id: str, progress: Progress) -> None:
        release.wait(5)
        for done in range(0, 101, 10):
            progress(done, 100)

    installer = ModelInstaller(install, events)
    installer.install("m")
    assert installer.installing("m")
    assert installer.progress("m") == 0.0
    with pytest.raises(ConflictError):
        installer.install("other")
    release.set()
    deadline = time.monotonic() + 5
    while installer.installing("m") and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not installer.installing("m")
    while not any(e.type == "model.done" for e in got) and time.monotonic() < deadline:
        time.sleep(0.01)
    progress = [e.payload.progress for e in got if e.type == "model.progress"]
    assert progress[0] == 0.0
    assert progress[-1] == 1.0
    assert got[-1].type == "model.done"
    assert got[-1].payload.error is None


def test_installer_reports_failures() -> None:
    events: Hub[EventMessage] = Hub()
    got = collect(events)

    def install(model_id: str, progress: Progress) -> None:
        raise NotFoundError("gone")

    installer = ModelInstaller(install, events)
    installer.install("m")
    deadline = time.monotonic() + 5
    while not got and time.monotonic() < deadline:
        time.sleep(0.01)
    assert got[-1].payload.error == "gone"
    assert installer.error("m") == "gone"


def test_models_list_the_default_and_install(client: TestClient) -> None:
    models = client.get("/models", headers=AUTH).json()
    default = next(m for m in models if m["default"])
    assert not default["installed"]  # simulated engine: nothing installed at start
    assert client.post("/models/nope/install", headers=AUTH).status_code == 404
    with client.websocket_connect("ws://127.0.0.1/ws/events", subprotocols=WS) as ws:
        r = client.post(f"/models/{default['id']}/install", headers=AUTH)
        assert r.status_code == 202
        types: list[str] = []
        while "model.done" not in types:
            types.append(ws.receive_json()["type"])
    assert "model.progress" in types
    again = next(m for m in client.get("/models", headers=AUTH).json() if m["default"])
    assert again["installed"]


def test_live_summary_events(client: TestClient) -> None:
    with client.websocket_connect("ws://127.0.0.1/ws/events", subprotocols=WS) as ws:
        r = client.post(
            "/live/start",
            headers=AUTH,
            json={"source": "synthetic", "profile_id": "road-endurance"},
        )
        assert r.status_code == 200
        summary = None
        for _ in range(500):
            event = ws.receive_json()
            if event["type"] == "live.summary" and event["payload"]["strokes"] >= 2:
                summary = event["payload"]
                break
        client.post("/live/stop", headers=AUTH)
    assert summary is not None
    assert summary["metrics"]["knee_bdc_flexion"]["median"] is not None
    assert {f["metric"] for f in summary["findings"]} >= {"knee_bdc_flexion"}
    assert "recommendations" not in summary  # live values are indicative only


def test_recording_from_live_mode(client: TestClient) -> None:
    assert client.post("/live/record", headers=AUTH, json={}).status_code == 503  # not live
    client.post("/live/start", headers=AUTH, json={"source": "synthetic"})
    body = {"duration_s": 10, "view": "left", "delay_s": 0}
    r = client.post("/live/record", headers=AUTH, json=body)
    assert r.status_code == 200
    assert r.json()["recording"]["state"] == "armed"
    deadline = time.monotonic() + 40
    recording: dict[str, Any] = {}
    seen: set[str] = set()
    while time.monotonic() < deadline:
        recording = client.get("/live", headers=AUTH).json()["recording"]
        seen.add(recording["state"])
        if recording["state"] in ("submitted", "failed"):
            break
        time.sleep(0.2)
    client.post("/live/stop", headers=AUTH)
    assert recording["state"] == "submitted", recording
    assert "recording" in seen  # it started by itself on the steady cadence
    job_id = recording["job_id"]
    job: dict[str, Any] = {}
    while time.monotonic() < deadline + 60:
        job = client.get(f"/jobs/{job_id}", headers=AUTH).json()
        if job["status"] in ("done", "failed"):
            break
        time.sleep(0.2)
    assert job["status"] == "done", job
    detail = client.get(f"/sessions/{job['session_id']}", headers=AUTH).json()
    (capture,) = detail["captures"]
    assert capture["view"] == "left"
    analysis = capture["analysis"]
    assert analysis["duration_s"] == pytest.approx(10.0, abs=0.5)
    assert analysis["cadence_rpm"] == pytest.approx(90.0, rel=0.05)
    # The replay copy is on the recording's clock, like the track it is drawn with (#42).
    while client.get("/jobs", headers=AUTH).json() and time.monotonic() < deadline + 90:
        time.sleep(0.2)
    playback = client.get(f"/captures/{capture['id']}/playback", headers=AUTH).json()
    track = client.get(f"/tracks/{capture['track_id']}", headers=AUTH).json()
    assert set(track["ts"]) <= set(playback["ts"])


def test_recording_start_delay(client: TestClient) -> None:
    client.post("/live/start", headers=AUTH, json={"source": "synthetic"})
    try:
        too_long = {"delay_s": 61, "auto_start": False}
        assert client.post("/live/record", headers=AUTH, json=too_long).status_code == 422
        body = {"delay_s": 2, "auto_start": False, "duration_s": 10}
        recording = client.post("/live/record", headers=AUTH, json=body).json()["recording"]
        assert recording["state"] == "countdown"
        assert recording["delay_s"] == 2
        assert recording["starts_in_s"] == pytest.approx(2.0)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and recording["state"] == "countdown":
            time.sleep(0.2)
            recording = client.get("/live", headers=AUTH).json()["recording"]
        assert recording["state"] == "recording", recording
        assert recording["starts_in_s"] is None
        cancelled = client.delete("/live/record", headers=AUTH).json()["recording"]
        assert cancelled["state"] == "idle"
    finally:
        client.post("/live/stop", headers=AUTH)
