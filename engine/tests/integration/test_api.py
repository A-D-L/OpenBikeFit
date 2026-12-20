from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openbikefit.adapters.api.preview import decode_preview
from openbikefit.adapters.api.security import WS_PROTOCOL
from starlette.websockets import WebSocketDisconnect

WaitJob = Callable[[str], dict[str, Any]]

pytestmark = pytest.mark.integration

SECRET = "test-secret"  # same as conftest.py
AUTH = {"Authorization": f"Bearer {SECRET}"}
WS = [WS_PROTOCOL, f"token.{SECRET}"]


def test_health_and_version_need_no_token(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    v = client.get("/version").json()
    assert v["protocol"] == 1
    assert "CPUExecutionProvider" in v["providers"]


def test_token_is_required(client: TestClient) -> None:
    r = client.get("/sessions")
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")
    assert client.get("/sessions", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/sessions", headers=AUTH).json() == []


def test_foreign_host_is_rejected(client: TestClient) -> None:
    r = client.get("/health", headers={"Host": "evil.example:8080"})
    assert r.status_code == 403
    assert r.json()["code"] == "forbidden_host"


def test_cors_only_for_tauri_origins(client: TestClient) -> None:
    ok = client.options(
        "/sessions", headers={"Origin": "tauri://localhost", "Access-Control-Request-Method": "GET"}
    )
    assert ok.headers.get("access-control-allow-origin") == "tauri://localhost"
    bad = client.options(
        "/sessions",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in bad.headers


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "DELETE"])
def test_cors_allows_every_method_the_api_uses(client: TestClient, method: str) -> None:
    """The interface saves the questionnaire with PUT: a missing method fails in the webview."""
    r = client.options(
        "/sessions/x/symptoms",
        headers={"Origin": "tauri://localhost", "Access-Control-Request-Method": method},
    )
    assert r.status_code == 200, r.text
    assert method in r.headers["access-control-allow-methods"]


def test_catalogue(client: TestClient) -> None:
    models = client.get("/models", headers=AUTH).json()
    rtm = next(m for m in models if m["id"] == "rtmpose-m-halpe26")
    assert rtm["supported"]
    assert rtm["heel_toe"]
    profiles = client.get("/profiles", headers=AUTH).json()
    endurance = next(p for p in profiles if p["id"] == "road-endurance")
    assert endurance["ranges"]["knee_bdc_flexion"]["sources"]


def test_bad_inputs_are_problems(client: TestClient, tmp_path: Path) -> None:
    r = client.post("/analyses", headers=AUTH, json={"video_path": str(tmp_path / "none.mp4")})
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"
    assert client.get("/sessions/missing", headers=AUTH).status_code == 404
    r = client.post("/analyses", headers=AUTH, json={"video_path": "x", "unknown": 1})
    assert r.status_code == 422


def test_analysis_flow(client: TestClient, wait_job: WaitJob, full_video: Path) -> None:
    video = full_video
    with client.websocket_connect("ws://127.0.0.1/ws/events", subprotocols=WS) as ws:
        r = client.post(
            "/analyses", headers=AUTH, json={"video_path": str(video), "mm_per_px": 0.5}
        )
        assert r.status_code == 202
        job = wait_job(r.json()["id"])
        assert job["status"] == "done", job
        types: set[str] = set()
        while "job.done" not in types:
            types.add(ws.receive_json()["type"])
        assert "job.progress" in types

    session_id = job["session_id"]
    (item,) = client.get("/sessions", headers=AUTH).json()
    assert item["session"]["id"] == session_id
    assert item["views"] == ["left"]
    assert item["context"] is None  # not attached to a bike
    detail = client.get(f"/sessions/{session_id}", headers=AUTH).json()
    (capture,) = detail["captures"]
    analysis = capture["analysis"]
    assert analysis["strokes"] >= 10
    assert analysis["quality"]["level"] in ("high", "medium", "low")
    assert capture["camera"]["mm_per_px"] == 0.5
    assert item["quality_level"] == analysis["quality"]["level"]
    assert item["knee_bdc_flexion"] == analysis["metrics"]["knee_bdc_flexion"]["median"]
    provenance = capture["provenance"]
    assert provenance["model_id"] == "simulated"
    assert provenance["algorithm_version"] == analysis["algorithm_version"]

    angles = client.get(f"/captures/{capture['id']}/angles", headers=AUTH).json()
    assert len(angles["ts"]) == len(angles["knee_flexion"]) == analysis["frames"]
    assert angles["bdc_indices"] == analysis["bdc_indices"]
    bdc = [angles["knee_flexion"][i] for i in angles["bdc_indices"]]
    median_bdc = sorted(bdc)[len(bdc) // 2]
    assert abs(median_bdc - analysis["metrics"]["knee_bdc_flexion"]["median"]) < 2.0

    track = client.get(f"/tracks/{capture['track_id']}", headers=AUTH).json()
    assert len(track["ts"]) == analysis["frames"]
    assert len(track["points"][0]) == 19

    ticket = client.post(f"/captures/{capture['id']}/video-ticket", headers=AUTH).json()
    assert client.get(ticket["url"]).status_code == 200
    assert client.get(f"/captures/{capture['id']}/video?ticket=forged").status_code == 401
    assert client.get("/storage", headers=AUTH).json()["videos_bytes"] > 0

    assert client.delete(f"/captures/{capture['id']}/video", headers=AUTH).status_code == 204
    assert client.get("/storage", headers=AUTH).json()["videos_bytes"] == 0
    assert client.delete(f"/sessions/{session_id}", headers=AUTH).status_code == 204
    assert client.get("/sessions", headers=AUTH).json() == []


def test_websocket_needs_token(client: TestClient) -> None:
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(
            "ws://127.0.0.1/ws/events", subprotocols=[WS_PROTOCOL, "token.wrong"]
        ) as ws,
    ):
        ws.receive_text()
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(
            "ws://127.0.0.1/ws/events", subprotocols=WS, headers={"Origin": "https://evil.example"}
        ) as ws,
    ):
        ws.receive_text()


def test_live_synthetic_preview(client: TestClient) -> None:
    with client.websocket_connect("ws://127.0.0.1/ws/preview", subprotocols=WS) as ws:
        status = client.post("/live/start", headers=AUTH, json={"source": "synthetic"}).json()
        assert status["running"]
        assert (
            client.post("/live/start", headers=AUTH, json={"source": "synthetic"}).status_code
            == 409
        )
        header, jpeg = decode_preview(ws.receive_bytes())
        assert jpeg[:2] == b"\xff\xd8"
        assert header.points is not None
        assert len(header.points) == 19
        assert header.jpeg_width <= 960
    stopped = client.post("/live/stop", headers=AUTH).json()
    assert not stopped["running"]
    assert stopped["processed"] > 0
    assert client.post("/live/start", headers=AUTH, json={"source": "nope"}).status_code == 404
