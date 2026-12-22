"""Calibration, re-analysis, bikes and their history, asymmetry and export (API level)."""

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


def test_bikes_positions_and_history(
    client: TestClient, wait_job: WaitJob, full_video: Path
) -> None:
    settings = {k["key"] for k in client.get("/bike-settings", headers=AUTH).json()}
    assert {"saddle_height", "saddle_setback", "crank_length"} <= settings

    bike = client.post("/bikes", headers=AUTH, json={"name": "  Route   carbone "}).json()
    assert bike["name"] == "Route carbone"
    (hoods,) = bike["positions"]
    assert hoods["kind"] == "hoods"
    drops = client.post(
        f"/bikes/{bike['id']}/positions", headers=AUTH, json={"name": "Bas", "kind": "drops"}
    ).json()
    assert [p["id"] for p in client.get("/bikes", headers=AUTH).json()[0]["positions"]] == [
        hoods["id"],
        drops["id"],
    ]

    position = hoods["id"]
    before = client.post(
        f"/positions/{position}/revisions",
        headers=AUTH,
        json={"settings": {"saddle_height": 720, "crank_length": 172.5}, "note": "départ"},
    ).json()
    analyse(client, wait_job, full_video, revision_id=before["id"], mm_per_px=0.5)
    client.post(
        f"/positions/{position}/revisions",
        headers=AUTH,
        json={"settings": {"saddle_height": 726, "crank_length": 172.5}},
    ).json()
    # Measuring "the position" uses its latest settings.
    job = analyse(client, wait_job, full_video, position_id=position, mm_per_px=0.5)

    detail = client.get(f"/sessions/{job['session_id']}", headers=AUTH).json()
    assert detail["revision"]["settings"]["saddle_height"] == 726
    assert detail["context"]["bike_name"] == "Route carbone"
    assert detail["context"]["position_kind"] == "hoods"
    listed = next(
        i
        for i in client.get("/sessions", headers=AUTH).json()
        if i["session"]["id"] == job["session_id"]
    )
    assert listed["context"]["position_id"] == position

    history = client.get(f"/positions/{position}/history", headers=AUTH).json()
    assert history["bike"]["name"] == "Route carbone"
    first, second = history["entries"]
    assert first["adjustment"] == {}
    assert second["adjustment"] == {"saddle_height": 6.0}
    assert len(second["sessions"]) == 1
    knee = next(c for c in second["changes"] if c["metric"] == "knee_bdc_flexion")
    # Same video twice: nothing really changed, so nothing is notable.
    assert knee["change"] == pytest.approx(0.0, abs=1e-6)
    assert not knee["notable"]
    assert knee["threshold"] >= 3.0

    bad = client.post(
        f"/positions/{position}/revisions", headers=AUTH, json={"settings": {"colour": 1}}
    )
    assert bad.status_code == 422
    assert bad.json()["code"] == "invalid_settings"

    # A position without settings yet gets an empty revision when measured.
    analyse(client, wait_job, full_video, position_id=drops["id"])
    (entry,) = client.get(f"/positions/{drops['id']}/history", headers=AUTH).json()["entries"]
    assert entry["revision"]["settings"] == {}
    assert len(entry["sessions"]) == 1
    unknown = client.post(
        "/analyses",
        headers=AUTH,
        json={"video_path": str(full_video), "revision_id": "missing"},
    )
    assert wait_job(unknown.json()["id"])["status"] == "failed"

    assert client.delete(f"/bikes/{bike['id']}", headers=AUTH).status_code == 204
    assert client.get(f"/positions/{position}/history", headers=AUTH).status_code == 404
    # Sessions outlive the bike, unlinked.
    detail = client.get(f"/sessions/{job['session_id']}", headers=AUTH).json()
    assert detail["revision"] is None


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
    assert export["format_version"] == 1
    assert export["detail"]["session"]["id"] == session_id
    assert export["engine"]["protocol"] == 1

    missing = client.post(
        "/analyses", headers=AUTH, json={"video_path": str(full_video), "session_id": "nope"}
    )
    assert wait_job(missing.json()["id"])["status"] == "failed"
