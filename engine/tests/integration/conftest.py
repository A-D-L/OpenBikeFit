"""Shared fixtures for the API tests: an engine in simulated mode and a rider video."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import cv2
import pytest
from fastapi.testclient import TestClient
from openbikefit import simulation
from openbikefit.adapters.api.app import create_app
from openbikefit.adapters.capture.sources import render_rider
from openbikefit.bootstrap import Config, build_services

SECRET = "test-secret"
AUTH_HEADERS = {"Authorization": f"Bearer {SECRET}"}
BASE = "http://127.0.0.1"
FULL_SIZE = (1600, 1200)  # the simulated processor's pixel space
FPS = 30.0

WaitJob = Callable[[str], dict[str, Any]]


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    config = Config(
        data_dir=tmp_path / "data",
        models_dir=tmp_path / "models",
        manifest=Path(__file__).resolve().parents[3] / "models" / "manifest.json",
        simulated=True,
    )
    app = create_app(build_services(config, SECRET))
    with TestClient(app, base_url=BASE) as c:
        yield c


@pytest.fixture
def wait_job(client: TestClient) -> WaitJob:
    def wait(job_id: str, timeout: float = 60.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job: dict[str, Any] = client.get(f"/jobs/{job_id}", headers=AUTH_HEADERS).json()
            if job["status"] in ("done", "failed"):
                return job
            time.sleep(0.1)
        raise AssertionError("job did not finish")

    return wait


def wait_copies(client: TestClient, timeout: float = 60.0) -> None:
    """The video to replay is prepared by a job of its own, after the report (issue #64)."""
    deadline = time.monotonic() + timeout
    while client.get("/jobs", headers=AUTH_HEADERS).json():
        assert time.monotonic() < deadline, "jobs still running"
        time.sleep(0.1)


@pytest.fixture
def wait_idle(client: TestClient) -> Callable[[], None]:
    return lambda: wait_copies(client)


@pytest.fixture(scope="session")
def full_video(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Eight seconds of the simulated rider, drawn at full size."""
    video = tmp_path_factory.mktemp("full") / "rider.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter.fourcc(*"MJPG"), FPS, FULL_SIZE)
    g, m = simulation.RiderGeometry(), simulation.Motion()
    for i in range(int(8 * FPS)):
        writer.write(render_rider(i / FPS, *FULL_SIZE, g, m))
    writer.release()
    return video
