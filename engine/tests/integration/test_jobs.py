"""Pause, resume and stop of an analysis (issue #58)."""

from __future__ import annotations

import shutil
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openbikefit.adapters.api.hub import Hub
from openbikefit.adapters.api.jobs import Job, JobManager, Progress
from openbikefit.adapters.api.schemas import EventMessage
from openbikefit.application.use_cases.analyze_video import AnalyzeVideoRequest
from openbikefit.bootstrap import Config, build_services
from openbikefit.domain.errors import CancelledByRiderError, ConflictError, NotFoundError

AUTH_HEADERS = {"Authorization": "Bearer test-secret"}  # see conftest.py

STEPS = 200


class Counter:
    """A job that counts its frames."""

    def __init__(self) -> None:
        self.frames = 0

    def __call__(self, progress: Progress) -> tuple[str, str]:
        while self.frames < STEPS:
            progress(self.frames / STEPS)
            self.frames += 1
            time.sleep(0.005)
        return "session", "capture"


def until(condition: Callable[[], bool], timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition never met"
        time.sleep(0.005)


@pytest.fixture
def jobs() -> Iterator[JobManager]:
    events: Hub[EventMessage] = Hub()
    manager = JobManager(lambda: pytest.fail("no analysis here"), events)
    yield manager
    manager.shutdown()


def queue(jobs: JobManager, name: str, work: Counter) -> Job:
    return jobs._queue(Job(name, "queued"), work)


def test_a_paused_job_waits_then_goes_on_from_the_same_frame(jobs: JobManager) -> None:
    work = Counter()
    queue(jobs, "a", work)
    until(lambda: work.frames > 3)
    assert jobs.pause("a").status == "paused"
    assert jobs.pause("a").status == "paused"  # clicked twice
    time.sleep(0.05)
    held = work.frames
    time.sleep(0.1)
    assert work.frames == held
    assert [j.status for j in jobs.active()] == ["paused"]
    assert jobs.resume("a").status == "running"
    until(lambda: jobs.get("a").status == "done")
    assert work.frames == STEPS
    assert jobs.active() == []
    with pytest.raises(ConflictError):
        jobs.pause("a")


@pytest.mark.parametrize("paused", [False, True])
def test_a_job_stops_even_while_paused_and_frees_the_next(jobs: JobManager, paused: bool) -> None:
    work, following = Counter(), Counter()
    queue(jobs, "a", work)
    queue(jobs, "b", following)
    until(lambda: work.frames > 3)
    assert [(j.id, j.status) for j in jobs.active()] == [("a", "running"), ("b", "queued")]
    if paused:
        jobs.pause("a")
    jobs.cancel("a")
    until(lambda: jobs.get("a").status == "cancelled")
    assert work.frames < STEPS
    until(lambda: jobs.get("b").status == "done")
    assert jobs.cancel("b").status == "done"  # too late: the result stands


def test_a_waiting_recording_is_dropped_with_its_file(jobs: JobManager, tmp_path: Path) -> None:
    work = Counter()
    queue(jobs, "a", work)
    until(lambda: work.frames > 0)
    recording, imported = tmp_path / "live.mp4", tmp_path / "ride.mp4"
    recording.write_bytes(b"live")
    imported.write_bytes(b"file")
    live = jobs.submit(AnalyzeVideoRequest(recording, delete_source=True))
    file = jobs.submit(AnalyzeVideoRequest(imported))
    assert (live.source, live.name) == ("live", None)
    assert (file.source, file.name) == ("file", "ride.mp4")
    with pytest.raises(ConflictError):
        jobs.pause(live.id)  # nothing to pause yet
    assert jobs.cancel(live.id).status == "cancelled"
    assert jobs.cancel(file.id).status == "cancelled"
    assert not recording.exists()
    assert imported.exists()
    assert [j.id for j in jobs.active()] == ["a"]
    until(lambda: jobs.get("a").status == "done")
    assert jobs.get(live.id).status == "cancelled"


def test_closing_the_engine_releases_a_paused_job(jobs: JobManager) -> None:
    work = Counter()
    queue(jobs, "a", work)
    until(lambda: work.frames > 0)
    jobs.pause("a")
    jobs.shutdown()
    until(lambda: jobs.get("a").status == "failed")
    until(lambda: not any(t.is_alive() for t in threading.enumerate() if "obf-job" in t.name))


def test_unknown_job(jobs: JobManager) -> None:
    for action in (jobs.pause, jobs.resume, jobs.cancel):
        with pytest.raises(NotFoundError):
            action("nope")


@pytest.mark.parametrize("live", [False, True])
def test_a_stopped_analysis_leaves_nothing(tmp_path: Path, full_video: Path, live: bool) -> None:
    services = build_services(
        Config(
            data_dir=tmp_path / "data",
            models_dir=tmp_path / "models",
            manifest=tmp_path / "none.json",
            simulated=True,
        ),
        "s",
    )
    source = tmp_path / "ride.avi"
    shutil.copyfile(full_video, source)
    request = AnalyzeVideoRequest(source, delete_source=live)
    calls: list[float] = []

    def stop_at_third(p: float) -> None:
        calls.append(p)
        if len(calls) == 3:
            raise CancelledByRiderError("stopped by the rider")

    videos = tmp_path / "data" / "videos"
    with pytest.raises(CancelledByRiderError):
        services.jobs._analyze().execute(request, stop_at_third)
    assert len(calls) == 3  # asked on every frame, stopped at once
    assert list(videos.iterdir()) == []
    assert services.sessions.list() == []
    assert source.exists() is not live
    if live:
        return
    # The same file already analysed: stopping a second analysis must not take its video away.
    services.jobs._analyze().execute(request)
    stored = sorted(videos.iterdir())
    calls.clear()
    with pytest.raises(CancelledByRiderError):
        services.jobs._analyze().execute(request, stop_at_third)
    assert sorted(videos.iterdir()) == stored


def test_the_report_comes_before_the_video_to_replay(client: TestClient, full_video: Path) -> None:
    job = client.post("/analyses", json={"video_path": str(full_video)}, headers=AUTH_HEADERS)
    first = job.json()["id"]

    def get(path: str) -> Any:
        return client.get(path, headers=AUTH_HEADERS).json()

    until(lambda: get(f"/jobs/{first}")["status"] == "done", timeout=60)
    done = get(f"/jobs/{first}")
    capture = done["capture_id"]
    assert get(f"/sessions/{done['session_id']}")["captures"][0]["analysis"] is not None
    copies = [j for j in get("/jobs") if j["kind"] == "playback"]
    if copies:  # not over yet: asking again follows the same job
        assert copies[0]["capture_id"] == capture
        again = client.post(f"/captures/{capture}/playback", headers=AUTH_HEADERS)
        assert again.status_code == 409 or again.json()["id"] == copies[0]["id"]
    until(lambda: get("/jobs") == [], timeout=60)
    assert get(f"/captures/{capture}/playback")["fps"] > 0


def test_deleting_an_analysis_ends_its_copy_first(client: TestClient, full_video: Path) -> None:
    job = client.post("/analyses", json={"video_path": str(full_video)}, headers=AUTH_HEADERS)
    path = f"/jobs/{job.json()['id']}"
    until(lambda: client.get(path, headers=AUTH_HEADERS).json()["status"] == "done", timeout=60)
    session = client.get(path, headers=AUTH_HEADERS).json()["session_id"]
    assert client.delete(f"/sessions/{session}", headers=AUTH_HEADERS).status_code == 204
    assert client.get("/jobs", headers=AUTH_HEADERS).json() == []
    assert client.get("/storage", headers=AUTH_HEADERS).json()["videos_bytes"] == 0


def test_jobs_over_http(client: TestClient, full_video: Path) -> None:
    assert client.get("/jobs").status_code == 401
    assert client.get("/jobs", headers=AUTH_HEADERS).json() == []
    body = {"video_path": str(full_video)}
    job = client.post("/analyses", json=body, headers=AUTH_HEADERS).json()
    assert (job["kind"], job["source"], job["name"]) == ("analysis", "file", "rider.avi")
    assert (job["view"], job["bike_id"]) == (None, None)  # the side is found by the analysis
    assert client.post(f"/jobs/{job['id']}/cancel", headers=AUTH_HEADERS).status_code == 200
    until(
        lambda: (
            client.get(f"/jobs/{job['id']}", headers=AUTH_HEADERS).json()["status"] == "cancelled"
        )
    )
    assert client.get("/jobs", headers=AUTH_HEADERS).json() == []
    assert client.post("/jobs/nope/pause", headers=AUTH_HEADERS).status_code == 404
    assert client.post(f"/jobs/{job['id']}/pause", headers=AUTH_HEADERS).status_code == 409


def test_a_bike_is_not_deleted_under_a_running_analysis(
    client: TestClient, full_video: Path
) -> None:
    """Its analysis would end without the bike it is added to, and be lost."""
    bike = client.post("/bikes", headers=AUTH_HEADERS, json={"name": "Route"}).json()["id"]
    request = {"video_path": str(full_video), "bike_id": bike}
    job = client.post("/analyses", headers=AUTH_HEADERS, json=request).json()["id"]
    for query in ("", "?analyses=true"):
        refused = client.delete(f"/bikes/{bike}{query}", headers=AUTH_HEADERS)
        assert (refused.status_code, refused.json()["code"]) == (409, "conflict")
    client.post(f"/jobs/{job}/cancel", headers=AUTH_HEADERS)
    until(lambda: client.get("/jobs", headers=AUTH_HEADERS).json() == [])
    assert client.delete(f"/bikes/{bike}", headers=AUTH_HEADERS).status_code == 204
