from __future__ import annotations

import threading
import time
from datetime import UTC, datetime
from itertools import count
from pathlib import Path

import numpy as np
import pytest
from openbikefit import simulation as sim
from openbikefit.adapters.capture.sources import SyntheticSource, VideoFileSource
from openbikefit.adapters.inference.fake import SimulatedPoseProcessor
from openbikefit.adapters.profiles.catalog import ProfileCatalog
from openbikefit.adapters.storage.files import FileVideoStore, ParquetTrackStore
from openbikefit.adapters.storage.sqlite import SqliteRepository
from openbikefit.application.pipeline import FrameResult, PipelineStep
from openbikefit.application.ports import Frame
from openbikefit.application.runner import LatestSlot, ThreadedPipelineRunner
from openbikefit.application.use_cases.analyze_video import AnalyzeVideo, AnalyzeVideoRequest
from openbikefit.application.use_cases.live_preview import LivePreview
from openbikefit.application.use_cases.sessions import SessionCleanup, SessionQueries
from openbikefit.domain.analysis import KNEE_BDC
from openbikefit.domain.errors import ConflictError
from openbikefit.domain.skeleton import Pose, SkeletonCapabilities

pytestmark = pytest.mark.integration


def test_synthetic_source_and_simulated_processor_agree() -> None:
    src = SyntheticSource(duration_s=1.0, fps=10.0, realtime=False)
    frames = list(src.frames())
    assert len(frames) == 10
    assert frames[0].image.shape == (1200, 1600, 3)
    step = PipelineStep(SimulatedPoseProcessor())
    r = step.process(frames[3], now=frames[3].ts_arrival)
    assert r.side == "left"
    assert 20.0 < r.angles["knee_flexion"] < 120.0
    # The drawn knee is where the processor says it is.
    pose = r.pose
    assert pose is not None
    x, y = pose.xy[11].astype(int)
    assert frames[3].image[y, x].max() > 150


def test_latest_slot_drops_old_frames() -> None:
    slot = LatestSlot()
    img = np.zeros((2, 2, 3), np.uint8)
    assert not slot.put(Frame(img, 0.0, 0.0, "s", 0))
    assert slot.put(Frame(img, 0.1, 0.1, "s", 1))
    taken = slot.take(0.01)
    assert taken is not None
    assert taken.frame_id == 1
    slot.close()
    assert slot.closed
    assert slot.take(0.01) is None


class SlowProcessor(SimulatedPoseProcessor):
    def process(self, frame: Frame) -> Pose | None:
        time.sleep(0.03)
        return super().process(frame)

    @property
    def capabilities(self) -> SkeletonCapabilities:
        return super().capabilities


def test_runner_keeps_up_by_dropping_frames() -> None:
    results: list[FrameResult] = []
    done = threading.Event()

    def sink(_: Frame, r: FrameResult) -> None:
        results.append(r)

    src = SyntheticSource(duration_s=1.0, fps=100.0, width=320, height=240, realtime=True)
    runner = ThreadedPipelineRunner(src, PipelineStep(SlowProcessor()), sink)
    runner.start()
    deadline = time.monotonic() + 5.0
    while runner.running and time.monotonic() < deadline:
        time.sleep(0.05)
    runner.stop()
    done.set()
    stats = runner.stats
    assert stats.captured == 100
    assert stats.dropped > 0
    assert stats.processed == len(results) < stats.captured
    assert stats.errors == 0
    ids = [r.frame_id for r in results]
    assert ids == sorted(ids)


def test_live_preview_lifecycle() -> None:
    received: list[FrameResult] = []
    live = LivePreview(
        lambda _: SyntheticSource(fps=30.0, width=320, height=240),
        SimulatedPoseProcessor,
        lambda _, r: received.append(r),
    )
    status = live.start("synthetic")
    assert status.running
    with pytest.raises(ConflictError):
        live.start("synthetic")
    time.sleep(0.3)
    stopped = live.stop()
    assert not stopped.running
    assert received


def test_live_preview_reports_one_stop_per_session(caplog: pytest.LogCaptureFixture) -> None:
    # Leaving the live page stops live mode again and again: only the first stop is logged.
    live = LivePreview(
        lambda _: SyntheticSource(fps=30.0, width=320, height=240),
        SimulatedPoseProcessor,
        lambda _, __: None,
    )
    with caplog.at_level("INFO", logger="openbikefit.application.use_cases.live_preview"):
        live.start("synthetic")
        time.sleep(0.1)
        for _ in range(3):
            assert not live.stop().running
        live.start("synthetic")
        live.stop()
    stops = [r for r in caplog.records if r.getMessage().startswith("live mode stopped")]
    assert len(stops) == 2


def test_live_stands_aside_without_stopping_the_capture() -> None:
    """While an analysis uses the GPU (#67), frames are still captured, none is processed."""
    free = threading.Event()
    seen: list[int] = []
    runner = ThreadedPipelineRunner(
        SyntheticSource(realtime=True),
        PipelineStep(SimulatedPoseProcessor()),
        lambda frame, _: seen.append(frame.frame_id),
        may_process=free.is_set,
    )
    runner.start()
    try:
        time.sleep(0.4)
        assert seen == []
        assert runner.stats.captured > 3
        free.set()
        deadline = time.monotonic() + 5
        while not seen:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        free.clear()
    finally:
        started = time.monotonic()
        runner.stop()  # standing aside does not delay a stop
    assert time.monotonic() - started < 2
    assert not runner.running


def _use_case(
    tmp_path: Path,
) -> tuple[AnalyzeVideo, SqliteRepository, ParquetTrackStore, FileVideoStore]:
    repo = SqliteRepository(tmp_path / "db.sqlite3")
    tracks = ParquetTrackStore(tmp_path / "tracks")
    videos = FileVideoStore(tmp_path / "videos")
    ids = count()
    # The test video is drawn at half scale: so is the simulated processor.
    half = sim.scaled(sim.RiderGeometry(), 0.5)
    use_case = AnalyzeVideo(
        repository=repo,
        videos=videos,
        tracks=tracks,
        open_source=VideoFileSource,
        processor=SimulatedPoseProcessor(half),
        profiles=ProfileCatalog().get,
        new_id=lambda: f"id{next(ids)}",
        now=lambda: datetime.now(UTC),
    )
    return use_case, repo, tracks, videos


def test_analyze_video_end_to_end(tmp_path: Path, synthetic_video: Path) -> None:
    use_case, repo, tracks, videos = _use_case(tmp_path)
    progress: list[float] = []
    response = use_case.execute(
        AnalyzeVideoRequest(video_path=synthetic_video, mm_per_px=2.0), progress.append
    )
    r = response.result
    assert r.strokes >= 15
    assert r.cadence_rpm == pytest.approx(90.0, rel=0.03)
    assert r.metrics[KNEE_BDC].median == pytest.approx(
        sim.knee_flexion_at_bdc(sim.RiderGeometry()), abs=1.5
    )
    assert progress[-1] == 1.0
    assert progress == sorted(progress)

    detail = SessionQueries(repo, tracks).detail(response.session_id)
    (capture,) = detail.captures
    assert capture.has_video
    result = capture.latest_result
    assert result is not None
    assert result["strokes"] == r.strokes
    assert len(SessionQueries(repo, tracks).track(response.track_id)) == r.frames

    cleanup = SessionCleanup(repo, videos, tracks)
    assert cleanup.disk_usage_bytes() > 0
    cleanup.delete_video(response.capture_id)
    assert cleanup.disk_usage_bytes() == 0
    cleanup.delete_session(response.session_id)
    assert SessionQueries(repo, tracks).list() == []


def test_analyze_without_keeping_the_video(tmp_path: Path, synthetic_video: Path) -> None:
    use_case, repo, tracks, videos = _use_case(tmp_path)
    response = use_case.execute(AnalyzeVideoRequest(video_path=synthetic_video, keep_video=False))
    assert videos.used_bytes() == 0
    (capture,) = SessionQueries(repo, tracks).detail(response.session_id).captures
    assert not capture.has_video
    assert response.result.recommendations  # no scale: direction only, still advice
    assert response.result.recommendations[0].change_mm is None
