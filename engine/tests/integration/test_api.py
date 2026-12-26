from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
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
    assert item["bike"] is None  # not attached to a bike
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


def test_replay_with_the_skeleton(
    client: TestClient,
    wait_job: WaitJob,
    wait_idle: Callable[[], None],
    full_video: Path,
    tmp_path: Path,
) -> None:
    """Issue #42: the interface replays a WebM copy, frame k drawn with the track's row ts[k]."""
    job = wait_job(
        client.post("/analyses", headers=AUTH, json={"video_path": str(full_video)}).json()["id"]
    )
    wait_idle()
    (capture,) = client.get(f"/sessions/{job['session_id']}", headers=AUTH).json()["captures"]
    assert capture["has_playback"]
    playback = client.get(f"/captures/{capture['id']}/playback", headers=AUTH).json()
    track = client.get(f"/tracks/{capture['track_id']}", headers=AUTH).json()
    assert playback["fps"] == 30.0
    assert set(track["ts"]) <= set(playback["ts"])

    ticket = client.post(f"/captures/{capture['id']}/video-ticket", headers=AUTH).json()
    video = client.get(ticket["url"])
    assert video.status_code == 200
    assert video.headers["content-type"] == "video/webm"
    copy = tmp_path / "copy.webm"
    copy.write_bytes(video.content)
    cap = cv2.VideoCapture(str(copy))
    assert int(cap.get(cv2.CAP_PROP_FOURCC)).to_bytes(4, "little") in (b"VP80", b"VP90")
    assert int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) == 960  # 1600×1200 scaled down
    cap.release()
    partial = client.get(ticket["url"], headers={"Range": "bytes=0-99"})
    assert partial.status_code == 206  # the webview seeks with ranges
    assert len(partial.content) == 100

    path = f"/captures/{capture['id']}/playback"
    assert client.post(path, headers=AUTH).status_code == 409  # already there
    assert client.post("/captures/nope/playback", headers=AUTH).status_code == 404

    # A capture analysed before #42: no copy, orientation not stored. It plays the stored video
    # until the copy is prepared.
    data = tmp_path / "data"
    db = sqlite3.connect(data / "openbikefit.sqlite3")
    db.execute("PRAGMA foreign_keys = ON")
    with db:
        (filename,) = db.execute(
            "SELECT filename FROM videos JOIN playbacks ON videos.id = playbacks.video_id"
        ).fetchone()
        db.execute("DELETE FROM videos WHERE filename = ?", (filename,))  # and its playback
        (data / "videos" / filename).unlink()
        (camera,) = db.execute("SELECT camera FROM captures").fetchone()
        old = {k: v for k, v in json.loads(camera).items() if k not in ("turns", "roll_deg")}
        db.execute("UPDATE captures SET camera = ?", (json.dumps(old),))
    db.close()
    assert client.get(path, headers=AUTH).status_code == 404
    ticket = client.post(f"/captures/{capture['id']}/video-ticket", headers=AUTH).json()
    assert client.get(ticket["url"]).headers["content-type"] != "video/webm"
    r = client.post(path, headers=AUTH)
    assert r.status_code == 202
    assert wait_job(r.json()["id"])["status"] == "done"
    assert client.get(path, headers=AUTH).json()["ts"] == playback["ts"]

    assert client.delete(f"/captures/{capture['id']}/video", headers=AUTH).status_code == 204
    assert client.get("/storage", headers=AUTH).json()["videos_bytes"] == 0
    assert client.post(path, headers=AUTH).status_code == 404  # no video any more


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
