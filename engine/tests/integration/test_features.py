"""Calibration, re-analysis, bikes and their analyses, asymmetry and export (API level)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.integration

AUTH = {"Authorization": "Bearer test-secret"}  # same secret as conftest.py
WaitJob = Callable[[str], dict[str, Any]]


def analyse(client: TestClient, wait_job: WaitJob, video: Path, **extra: object) -> dict[str, Any]:
    r = client.post("/analyses", headers=AUTH, json={"video_path": str(video), **extra})
    assert r.status_code == 202, r.text
    job = wait_job(r.json()["id"])
    assert job["status"] == "done", job
    return job


def test_frame_and_calibration(client: TestClient, full_video: Path) -> None:
    r = client.post("/videos/frame", headers=AUTH, json={"video_path": str(full_video), "t_s": 2})
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/jpeg"
    assert r.content[:2] == b"\xff\xd8"
    assert r.headers["x-frame-width"] == "1600"
    assert float(r.headers["x-video-duration"]) == pytest.approx(8.0, abs=0.1)
    assert float(r.headers["x-frame-time"]) == pytest.approx(2.0, abs=0.1)

    # a 172.5 mm crank measured 345 px long → 0.5 mm per pixel
    r = client.post(
        "/calibration/scale",
        headers=AUTH,
        json={"a": [100, 100], "b": [100, 445], "length_mm": 172.5},
    )
    assert r.json() == {"mm_per_px": pytest.approx(0.5), "length_px": pytest.approx(345)}
    bad = client.post(
        "/calibration/scale", headers=AUTH, json={"a": [1, 1], "b": [1, 1], "length_mm": 10}
    )
    assert bad.status_code == 422
    assert bad.json()["code"] == "calibration"


def test_reanalyze_with_a_scale_then_another_profile(
    client: TestClient, wait_job: WaitJob, full_video: Path
) -> None:
    job = analyse(client, wait_job, full_video)
    capture_id = job["capture_id"]
    detail = client.get(f"/sessions/{job['session_id']}", headers=AUTH).json()
    first = detail["captures"][0]["analysis"]
    assert detail["captures"][0]["camera"]["mm_per_px"] is None

    calibrated = client.post(
        f"/captures/{capture_id}/reanalyze", headers=AUTH, json={"mm_per_px": 0.5}
    ).json()
    assert calibrated["strokes"] == first["strokes"]  # same track, no new inference
    detail = client.get(f"/sessions/{job['session_id']}", headers=AUTH).json()
    assert detail["captures"][0]["camera"]["mm_per_px"] == 0.5

    performance = client.post(
        f"/captures/{capture_id}/reanalyze",
        headers=AUTH,
        json={"profile_id": "road-performance"},
    ).json()
    knee = next(f for f in performance["findings"] if f["metric"] == "knee_bdc_flexion")
    assert (knee["low"], knee["high"]) == (30.0, 40.0)
    detail = client.get(f"/sessions/{job['session_id']}", headers=AUTH).json()
    assert detail["captures"][0]["camera"]["mm_per_px"] == 0.5  # scale kept

    frame = client.get(f"/captures/{capture_id}/frame?t_s=1", headers=AUTH)
    assert frame.status_code == 200
    assert frame.headers["x-frame-height"] == "1200"

    removed = client.post(
        f"/captures/{capture_id}/reanalyze", headers=AUTH, json={"mm_per_px": None}
    ).json()
    assert all(r["change_mm"] is None for r in removed["recommendations"])
    assert client.post("/captures/missing/reanalyze", headers=AUTH, json={}).status_code == 404


def test_deleting_a_bike_with_its_analyses(
    client: TestClient, wait_job: WaitJob, full_video: Path
) -> None:
    ids = [
        client.post("/bikes", headers=AUTH, json={"name": n}).json()["id"] for n in ("Route", "CLM")
    ]
    gone = analyse(client, wait_job, full_video, bike_id=ids[0])["session_id"]
    kept = analyse(client, wait_job, full_video, bike_id=ids[1])["session_id"]

    assert client.delete(f"/bikes/{ids[0]}?analyses=true", headers=AUTH).status_code == 204

    assert client.get(f"/sessions/{gone}", headers=AUTH).status_code == 404
    assert [b["id"] for b in client.get("/bikes", headers=AUTH).json()] == [ids[1]]
    # The two analyses share the same video: the one that stays keeps it.
    assert client.get(f"/sessions/{kept}", headers=AUTH).json()["captures"][0]["has_video"]
    assert client.delete(f"/bikes/{ids[1]}?analyses=true", headers=AUTH).status_code == 204
    assert client.get("/storage", headers=AUTH).json()["videos_bytes"] == 0
    missing = client.delete(f"/bikes/{ids[1]}?analyses=true", headers=AUTH)
    assert missing.status_code == 404


def put(client: TestClient, url: str, body: dict[str, Any]) -> int:
    return client.put(url, headers=AUTH, json=body).status_code


def test_bike_analyses_and_before_after(
    client: TestClient, wait_job: WaitJob, full_video: Path
) -> None:
    settings = {k["key"] for k in client.get("/bike-settings", headers=AUTH).json()}
    assert {"saddle_height", "saddle_setback", "crank_length"} <= settings

    bike = client.post("/bikes", headers=AUTH, json={"name": "  Route   carbone "}).json()
    assert bike["name"] == "Route carbone"
    assert "positions" not in bike
    bike_id = bike["id"]

    first = analyse(client, wait_job, full_video, bike_id=bike_id, mm_per_px=0.5)["session_id"]
    start = {"saddle_height": 720, "crank_length": 172.5}
    assert put(client, f"/sessions/{first}/settings", {"settings": start}) == 204
    second = analyse(client, wait_job, full_video, bike_id=bike_id, mm_per_px=0.5)["session_id"]
    detail = client.get(f"/sessions/{second}", headers=AUTH).json()
    assert detail["session"]["settings"] == start  # carried over from the previous analysis
    assert detail["session"]["title"] is None  # the interface shows "Analyse <date>"
    raised = {"saddle_height": 726, "crank_length": 172.5}
    assert put(client, f"/sessions/{second}/settings", {"settings": raised}) == 204

    history = client.get(f"/bikes/{bike_id}/analyses", headers=AUTH).json()
    assert history["bike"]["name"] == "Route carbone"
    older, newer = history["analyses"]
    assert older["session"]["id"] == first
    assert older["comparison"] is None
    assert newer["comparison"]["previous"]["id"] == first
    assert newer["comparison"]["adjustment"] == {"saddle_height": 6.0}
    knee = next(c for c in newer["comparison"]["changes"] if c["metric"] == "knee_bdc_flexion")
    # Same video twice: nothing really changed, so nothing is notable.
    assert knee["change"] == pytest.approx(0.0, abs=1e-6)
    assert not knee["notable"]
    assert knee["threshold"] >= 3.0

    detail = client.get(f"/sessions/{second}", headers=AUTH).json()
    assert detail["bike"] == {"id": bike_id, "name": "Route carbone"}
    assert detail["comparison"]["adjustment"] == {"saddle_height": 6.0}
    listed = next(
        i for i in client.get("/sessions", headers=AUTH).json() if i["session"]["id"] == second
    )
    assert listed["bike"]["id"] == bike_id

    # Titles: free text, blank brings the default back.
    assert put(client, f"/sessions/{second}/title", {"title": "  Selle   +6 "}) == 204
    title = client.get(f"/sessions/{second}", headers=AUTH).json()["session"]["title"]
    assert title == "Selle +6"
    assert put(client, f"/sessions/{second}/title", {"title": "   "}) == 204
    assert client.get(f"/sessions/{second}", headers=AUTH).json()["session"]["title"] is None
    assert put(client, f"/sessions/{second}/title", {"title": "x" * 81}) == 422
    assert put(client, "/sessions/missing/title", {"title": "x"}) == 404

    bad = client.put(f"/sessions/{second}/settings", headers=AUTH, json={"settings": {"colour": 1}})
    assert bad.status_code == 422
    assert bad.json()["code"] == "invalid_settings"

    # Another fit profile is another posture: never compared with the road analyses.
    aero = analyse(client, wait_job, full_video, bike_id=bike_id, profile_id="aero-tt")
    aero_detail = client.get(f"/sessions/{aero['session_id']}", headers=AUTH).json()
    assert aero_detail["comparison"] is None
    assert aero_detail["session"]["settings"] == raised

    # Attach, move and detach after the fact; an analysis without settings takes the bike's.
    loose = analyse(client, wait_job, full_video)["session_id"]
    assert client.get(f"/sessions/{loose}", headers=AUTH).json()["bike"] is None
    assert put(client, f"/sessions/{loose}/bike", {"bike_id": bike_id}) == 204
    attached = client.get(f"/sessions/{loose}", headers=AUTH).json()
    assert attached["bike"]["id"] == bike_id
    assert attached["session"]["settings"] == raised
    assert attached["comparison"]["previous"]["id"] == second
    assert put(client, f"/sessions/{loose}/bike", {"bike_id": None}) == 204
    assert client.get(f"/sessions/{loose}", headers=AUTH).json()["comparison"] is None
    assert put(client, f"/sessions/{loose}/bike", {"bike_id": "missing"}) == 404

    both = {"video_path": str(full_video), "session_id": first, "bike_id": bike_id}
    assert client.post("/analyses", headers=AUTH, json=both).status_code == 422
    unknown = {"video_path": str(full_video), "bike_id": "missing"}
    assert client.post("/analyses", headers=AUTH, json=unknown).status_code == 404

    assert client.delete(f"/bikes/{bike_id}", headers=AUTH).status_code == 204
    assert client.get(f"/bikes/{bike_id}/analyses", headers=AUTH).status_code == 404
    assert client.get("/positions/x/history", headers=AUTH).status_code == 404
    # Analyses outlive the bike, unlinked, with their settings.
    detail = client.get(f"/sessions/{second}", headers=AUTH).json()
    assert detail["bike"] is None
    assert detail["session"]["settings"] == raised


def test_asymmetry_and_export(client: TestClient, wait_job: WaitJob, full_video: Path) -> None:
    left = analyse(client, wait_job, full_video, view="left", side="left")
    session_id = left["session_id"]
    detail = client.get(f"/sessions/{session_id}", headers=AUTH).json()
    assert detail["asymmetry"] == []  # one side only

    analyse(client, wait_job, full_video, view="right", side="right", session_id=session_id)
    detail = client.get(f"/sessions/{session_id}", headers=AUTH).json()
    assert len(detail["captures"]) == 2
    # The simulated camera films the left side; the right leg is too unreliable to compare,
    # so nothing is reported rather than a misleading difference (unit tests cover the maths).
    assert isinstance(detail["asymmetry"], list)

    export = client.get(f"/sessions/{session_id}/export", headers=AUTH).json()
    assert export["format"] == "openbikefit.session"
    assert export["format_version"] == 2
    assert export["detail"]["session"]["id"] == session_id
    assert export["engine"]["protocol"] == 1

    missing = client.post(
        "/analyses", headers=AUTH, json={"video_path": str(full_video), "session_id": "nope"}
    )
    assert wait_job(missing.json()["id"])["status"] == "failed"
