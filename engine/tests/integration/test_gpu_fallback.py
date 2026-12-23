"""An analysis whose GPU fails starts again on the CPU, from the first frame (issue #47)."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from itertools import count
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openbikefit import simulation as sim
from openbikefit.adapters.api.hub import Hub
from openbikefit.adapters.api.jobs import Job, JobManager
from openbikefit.adapters.api.schemas import EventMessage, JobProgressEvent
from openbikefit.adapters.capture.sources import VideoFileSource
from openbikefit.adapters.inference.fake import SimulatedPoseProcessor
from openbikefit.adapters.inference.providers import CPU, DIRECTML
from openbikefit.adapters.profiles.catalog import ProfileCatalog
from openbikefit.adapters.storage.files import FileVideoStore, ParquetTrackStore
from openbikefit.adapters.storage.sqlite import SqliteRepository
from openbikefit.application.ports import (
    AcceleratorLostError,
    Frame,
    FrameSource,
    PoseFrameProcessor,
    ProcessorInfo,
)
from openbikefit.application.use_cases.analyze_video import AnalyzeVideo, AnalyzeVideoRequest
from openbikefit.domain.skeleton import Pose

pytestmark = pytest.mark.integration

AUTH_HEADERS = {"Authorization": "Bearer test-secret"}  # same secret as conftest.py

FAIL_AT_FRAME = 40
HALF = sim.scaled(sim.RiderGeometry(), 0.5)  # the test video is drawn at half scale


class FlakyGpu(SimulatedPoseProcessor):
    def __init__(self) -> None:
        super().__init__(HALF)
        self.frames = 0

    @property
    def info(self) -> ProcessorInfo:
        return ProcessorInfo("simulated", "1" * 64, DIRECTML, "fp32")

    def process(self, frame: Frame) -> Pose | None:
        self.frames += 1
        if self.frames > FAIL_AT_FRAME:
            raise AcceleratorLostError(DIRECTML, "887A0005 device removed")
        return super().process(frame)


class OnCpu(SimulatedPoseProcessor):
    @property
    def info(self) -> ProcessorInfo:
        return ProcessorInfo("simulated", "1" * 64, CPU, "fp32")


class Setup:
    def __init__(self, tmp_path: Path, processor: PoseFrameProcessor, fallback: bool) -> None:
        self.repo = SqliteRepository(tmp_path / "db.sqlite3")
        self.tracks = ParquetTrackStore(tmp_path / "tracks")
        self.videos = FileVideoStore(tmp_path / "videos")
        self.opened: list[Path] = []
        ids = count()

        def open_source(path: Path) -> FrameSource:
            self.opened.append(path)
            return VideoFileSource(path)

        self.use_case = AnalyzeVideo(
            repository=self.repo,
            videos=self.videos,
            tracks=self.tracks,
            open_source=open_source,
            processor=processor,
            profiles=ProfileCatalog().get,
            new_id=lambda: f"id{next(ids)}",
            now=lambda: datetime.now(UTC),
            fallback=(lambda: OnCpu(HALF)) if fallback else None,
        )


def test_a_lost_gpu_restarts_the_analysis_on_the_cpu(tmp_path: Path, synthetic_video: Path) -> None:
    # A live recording: the imported file is removed at once and the video is not kept.
    recording = tmp_path / "recording.avi"
    shutil.copy(synthetic_video, recording)
    setup = Setup(tmp_path, FlakyGpu(), fallback=True)
    progress: list[float] = []
    response = setup.use_case.execute(
        AnalyzeVideoRequest(video_path=recording, delete_source=True, keep_video=False),
        progress.append,
    )
    assert not recording.exists()
    assert len(setup.opened) == 2
    assert setup.opened[0] == setup.opened[1] != recording  # the stored copy, read twice

    source = VideoFileSource(synthetic_video)
    frames = source.info.frame_count
    source.close()
    (ref,) = setup.repo.list_tracks(response.capture_id)
    assert ref.key.provider == CPU  # the processor that produced the track
    assert setup.tracks.metadata(ref.id)["provider"] == CPU
    assert ref.frames == frames  # every frame once, none from the GPU run
    restart = next(i for i, p in enumerate(progress) if i and p < progress[i - 1])
    assert progress[restart] == 0.0
    assert progress[-1] == 1.0
    assert setup.videos.used_bytes() == 0


def test_without_failure_the_track_names_the_gpu(tmp_path: Path, synthetic_video: Path) -> None:
    class SteadyGpu(FlakyGpu):
        def process(self, frame: Frame) -> Pose | None:
            return SimulatedPoseProcessor.process(self, frame)

    setup = Setup(tmp_path, SteadyGpu(), fallback=True)
    response = setup.use_case.execute(AnalyzeVideoRequest(video_path=synthetic_video))
    (ref,) = setup.repo.list_tracks(response.capture_id)
    assert ref.key.provider == DIRECTML
    assert len(setup.opened) == 1


def test_without_a_fallback_the_analysis_fails(tmp_path: Path, synthetic_video: Path) -> None:
    setup = Setup(tmp_path, FlakyGpu(), fallback=False)
    with pytest.raises(AcceleratorLostError):
        setup.use_case.execute(AnalyzeVideoRequest(video_path=synthetic_video))
    assert setup.repo.list_sessions() == []


def test_the_acceleration_is_reported_and_the_gpu_can_be_tried_again(client: TestClient) -> None:
    assert client.get("/acceleration").status_code == 401
    body = client.get("/acceleration", headers=AUTH_HEADERS).json()
    assert body["mode"] in ("auto", "live", "cpu")
    assert body["live"][-1] == CPU
    assert body["degraded"] is None
    again = client.post("/acceleration/retry", headers=AUTH_HEADERS)
    assert again.status_code == 200
    assert again.json()["degraded"] is None


def test_the_cpu_mode_is_reported(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OBF_ACCELERATOR", "cpu")
    body = client.get("/acceleration", headers=AUTH_HEADERS).json()
    assert body == {
        "mode": "cpu",
        "live": [CPU],
        "analysis": CPU,
        "degraded": None,
        "crashed_provider": None,
    }


class Recorded(Hub[EventMessage]):
    def __init__(self) -> None:
        super().__init__()
        self.items: list[EventMessage] = []

    def publish(self, item: EventMessage) -> None:
        self.items.append(item)


def test_progress_going_back_to_zero_is_published() -> None:
    events = Recorded()
    jobs = JobManager(lambda: pytest.fail("no analysis here"), events)

    def work(progress: Callable[[float], None]) -> tuple[str, str]:
        for p in (0.4, 0.0, 0.5):  # the GPU failed at 40 %: the CPU starts again
            progress(p)
        return "session", "capture"

    job = jobs._queue(Job("job", "queued"), work)
    jobs._pool.shutdown(wait=True)
    assert jobs.get(job.id).status == "done"
    progress = [e.payload.progress for e in events.items if isinstance(e, JobProgressEvent)]
    assert progress == [0.4, 0.0, 0.5]
