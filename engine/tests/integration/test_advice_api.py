"""Symptom questionnaire and complete advice through the API (docs/BIKEFITTING.md §5)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

WaitJob = Callable[[str], dict[str, Any]]

pytestmark = pytest.mark.integration

SECRET = "test-secret"  # same as conftest.py
AUTH = {"Authorization": f"Bearer {SECRET}"}


def test_profiles_carry_their_approach(client: TestClient) -> None:
    profiles = {p["id"]: p for p in client.get("/profiles", headers=AUTH).json()}
    assert {"road-endurance", "holmes", "comfort", "pelvic-stability", "aero-tt"} <= set(profiles)
    holmes = profiles["holmes"]["approach"]
    assert holmes["basis"] == "static_converted"
    assert holmes["static_offset_deg"] == 5
    assert profiles["pelvic-stability"]["approach"]["order"][0] == "feet"
    assert "rear" in profiles["pelvic-stability"]["approach"]["needs"]


def test_symptoms_and_advice(client: TestClient, wait_job: WaitJob, full_video: Path) -> None:
    r = client.post("/analyses", headers=AUTH, json={"video_path": str(full_video)})
    job = wait_job(r.json()["id"])
    assert job["status"] == "done", job
    session_id = job["session_id"]

    empty = client.get(f"/sessions/{session_id}/symptoms", headers=AUTH).json()
    assert empty["symptoms"] == []

    report = {
        "symptoms": [
            {"zone": "knee_front", "side": "left", "intensity": 4, "triggers": ["climbing"]},
            {"zone": "low_back", "intensity": 3},
        ],
        "recent_changes": ["cleats"],
    }
    r = client.put(f"/sessions/{session_id}/symptoms", headers=AUTH, json=report)
    assert r.status_code == 204
    saved = client.get(f"/sessions/{session_id}/symptoms", headers=AUTH).json()
    assert saved["symptoms"][0]["zone"] == "knee_front"
    assert saved["recent_changes"] == ["cleats"]

    advice = client.get(
        f"/sessions/{session_id}/advice", headers=AUTH, params={"profile_id": "comfort"}
    ).json()
    assert advice["profile_id"] == "comfort"
    assert not advice["referral"]
    assert "left" in advice["measurements"]
    assert {h["symptom"] for h in advice["hypotheses"]} == {0, 1}
    assert advice["plan"]
    assert sum(step["now"] for step in advice["plan"]) <= 1
    assert "front" in advice["missing_views"]

    flagged = {**report, "red_flags": ["swelling_or_locking"]}
    client.put(f"/sessions/{session_id}/symptoms", headers=AUTH, json=flagged)
    advice = client.get(f"/sessions/{session_id}/advice", headers=AUTH).json()
    assert advice["referral"]
    assert advice["plan"] == []


def test_symptoms_validation(client: TestClient) -> None:
    r = client.put("/sessions/missing/symptoms", headers=AUTH, json={})
    assert r.status_code == 404
    bad = {"symptoms": [{"zone": "knee_front", "intensity": 12}]}
    assert client.put("/sessions/missing/symptoms", headers=AUTH, json=bad).status_code == 422
    assert client.get("/sessions/missing/advice", headers=AUTH).status_code == 404
