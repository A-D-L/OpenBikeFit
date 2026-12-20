from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from openbikefit import simulation as sim
from openbikefit.application.ports import Frame, SourceInfo
from openbikefit.application.use_cases.analyze_video import AnalyzeVideoRequest
from openbikefit.application.use_cases.live_recording import (
    CadenceGate,
    LiveRecorder,
    RecordingRequest,
    RecordingState,
    RecordingTee,
)
from openbikefit.domain.analysis import AnalysisResult, analyze
from openbikefit.domain.errors import ConflictError
from openbikefit.domain.fit import Profile

FPS = 30.0
INFO = SourceInfo(64, 48, FPS, None, "fake")
SUMMARY: AnalysisResult = analyze(sim.track(6.0, FPS), Profile("p", "P", ""), 1080)


PHONE_UP = (0.4, -9.8)  # a phone with an accelerometer, slightly off level


class FakeSource:
    def __init__(self, seconds: float) -> None:
        self._n = int(seconds * FPS)

    @property
    def info(self) -> SourceInfo:
        return INFO

    def frames(self) -> Iterator[Frame]:
        image = np.zeros((48, 64, 3), np.uint8)
        for i in range(self._n):
            yield Frame(image, i / FPS, 0.0, "fake", i, PHONE_UP)

    def close(self) -> None:
        pass


class FakeRecorder:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.frames: list[Frame] = []
        self.closed = False

    def write(self, frame: Frame) -> bool:
        self.frames.append(frame)
        return True

    def close(self) -> None:
        self.closed = True


class Harness:
    """Feeds a fake live source through the tee and the recorder, as live mode does."""

    def __init__(self, seconds: float) -> None:
        self.tee = RecordingTee(FakeSource(seconds))
        self.recorders: list[FakeRecorder] = []
        self.submitted: list[AnalyzeVideoRequest] = []
        self.discarded: list[Path] = []
        self.recorder = LiveRecorder(self.tee, self._new, self._submit, self.discarded.append)

    def _new(self, info: SourceInfo) -> FakeRecorder:
        r = FakeRecorder(Path(f"clip-{len(self.recorders)}.mp4"))
        self.recorders.append(r)
        return r

    def _submit(self, request: AnalyzeVideoRequest) -> str:
        self.submitted.append(request)
        return "job-1"

    def run(self, cadence: float | None = 90.0, stop_at: float | None = None) -> None:
        for frame in self.tee.frames():
            self.recorder.on_frame(frame.ts_source)
            if frame.frame_id % int(FPS) == 0:  # a summary about once a second
                self.recorder.on_summary(replace(SUMMARY, cadence_rpm=cadence or float("nan")))
            if stop_at is not None and frame.ts_source >= stop_at:
                self.recorder.stop()
                return


def test_cadence_gate_needs_a_steady_cadence() -> None:
    gate = CadenceGate(steady_s=5.0, tolerance_rpm=6.0)
    assert not any(gate.push(t, 90.0 + (10 if t % 2 else 0)) for t in range(10))
    gate.reset()
    results = [gate.push(float(t), 88.0 + t % 3) for t in range(8)]
    assert results.index(True) == 4  # five summaries in a row, about 5 s
    assert not gate.push(8.0, 30.0)  # stopping resets it


def test_auto_start_on_steady_cadence_then_analysis() -> None:
    h = Harness(seconds=30.0)
    request = RecordingRequest(
        auto_start=True,
        duration_s=12.0,
        analysis=AnalyzeVideoRequest(Path(), profile_id="road-performance"),
    )
    assert h.recorder.arm(request).state is RecordingState.ARMED
    with pytest.raises(ConflictError):
        h.recorder.arm(request)
    h.run()
    status = h.recorder.status()
    assert status.state is RecordingState.SUBMITTED
    assert status.job_id == "job-1"
    assert status.elapsed_s == pytest.approx(12.0, abs=0.1)
    (sent,) = h.submitted
    (clip,) = h.recorders
    assert clip.closed
    assert sent.video_path == clip.path
    assert sent.delete_source
    assert sent.profile_id == "road-performance"
    # Every written frame has its source timestamp, and the recording began after ~4-5 s.
    assert sent.timestamps == tuple(f.ts_source for f in clip.frames)
    assert sent.timestamps is not None
    assert 3.5 <= sent.timestamps[0] <= 6.0
    assert len(sent.timestamps) == pytest.approx(12.0 * FPS, abs=2)
    assert sent.camera_up == PHONE_UP  # the reference analysis levels the recording too


def test_manual_start_and_too_short_stop_is_discarded() -> None:
    h = Harness(seconds=30.0)
    h.recorder.arm(RecordingRequest(auto_start=False))
    assert h.recorder.status().state is RecordingState.RECORDING
    h.run(stop_at=4.0)
    status = h.recorder.status()
    assert status.state is RecordingState.FAILED
    assert status.error is not None
    assert "too short" in status.error
    assert h.discarded == [h.recorders[0].path]
    assert h.submitted == []


def test_no_cadence_never_starts_and_cancel() -> None:
    h = Harness(seconds=10.0)
    h.recorder.arm(RecordingRequest())
    h.run(cadence=None)
    assert h.recorder.status().state is RecordingState.ARMED
    assert h.recorders == []
    assert h.recorder.cancel().state is RecordingState.IDLE
