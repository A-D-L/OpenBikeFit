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
