"""The filmed side is found on the rider, and a wrong choice can be put right."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openbikefit import bootstrap
from openbikefit.adapters.inference.fake import SimulatedPoseProcessor
from openbikefit.domain.skeleton import Side

AUTH = {"Authorization": "Bearer test-secret"}  # see conftest.py
WaitJob = Callable[[str], dict[str, Any]]


def rider(monkeypatch: pytest.MonkeyPatch, near: Side) -> None:
    monkeypatch.setattr(
        bootstrap, "SimulatedPoseProcessor", lambda: SimulatedPoseProcessor(near=near)
    )


def analysed(client: TestClient, wait_job: WaitJob, video: Path, **body: Any) -> dict[str, Any]:
    job = client.post("/analyses", headers=AUTH, json={"video_path": str(video), **body}).json()
    session = wait_job(job["id"])["session_id"]
    detail: dict[str, Any] = client.get(f"/sessions/{session}", headers=AUTH).json()
    return detail


@pytest.mark.parametrize("near", ["left", "right"])
def test_the_side_is_found_on_the_rider(
    client: TestClient,
    wait_job: WaitJob,
    full_video: Path,
    monkeypatch: pytest.MonkeyPatch,
    near: Side,
) -> None:
    rider(monkeypatch, near)
    (capture,) = analysed(client, wait_job, full_video)["captures"]
    assert capture["view"] == capture["analysis"]["side"] == capture["filmed_side"] == near


def test_an_analysis_of_the_hidden_leg_is_put_right(
    client: TestClient, wait_job: WaitJob, full_video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rider was filmed from the right, with "left" chosen: what the interface did."""
    rider(monkeypatch, "right")
    detail = analysed(client, wait_job, full_video, view="left", side="left")
    (capture,) = detail["captures"]
    assert (capture["view"], capture["analysis"]["side"]) == ("left", "left")
    assert capture["filmed_side"] == "right"
    hidden = capture["analysis"]["quality"]["score"]

    path = f"/captures/{capture['id']}/reanalyze"
    assert client.post(path, headers=AUTH, json={"side": "right"}).json()["side"] == "right"
    fixed = client.get(f"/sessions/{detail['session']['id']}", headers=AUTH).json()
    (capture,) = fixed["captures"]
    assert capture["view"] == capture["analysis"]["side"] == capture["filmed_side"] == "right"
    assert capture["analysis"]["quality"]["score"] > (hidden or 0.0)

    # A later change of profile keeps the corrected side.
    client.post(path, headers=AUTH, json={"profile_id": "road-performance"})
    (capture,) = client.get(f"/sessions/{detail['session']['id']}", headers=AUTH).json()["captures"]
    assert capture["analysis"]["side"] == "right"
