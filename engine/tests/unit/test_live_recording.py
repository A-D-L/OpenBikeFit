from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from openbikefit import simulation as sim
from openbikefit.application.ports import Frame, SourceInfo
from openbikefit.application.use_cases.analyze_video import AnalyzeVideoRequest
from openbikefit.application.use_cases.live_recording import (
    MAX_FRAME_GAP_S,
    CadenceGate,
    LiveRecorder,
    RecordingRequest,
    RecordingState,
    RecordingStatus,
    RecordingTee,
)
from openbikefit.domain.analysis import AnalysisResult, analyze
from openbikefit.domain.errors import ConflictError
from openbikefit.domain.fit import Profile

FPS = 30.0
INFO = SourceInfo(64, 48, FPS, None, "fake")
SUMMARY: AnalysisResult = analyze(sim.track(6.0, FPS), Profile("p", "P", ""), 1080)


PHONE_UP = (0.4, -9.8)  # a phone with an accelerometer, slightly off level


def steady_clock(i: int) -> float:
    return i / FPS


class FakeSource:
    def __init__(self, seconds: float, clock: Callable[[int], float] = steady_clock) -> None:
        self._n = int(seconds * FPS)
        self._clock = clock

    @property
    def info(self) -> SourceInfo:
        return INFO

    def frames(self) -> Iterator[Frame]:
        image = np.zeros((48, 64, 3), np.uint8)
        for i in range(self._n):
            yield Frame(image, self._clock(i), 0.0, "fake", i, PHONE_UP)

    def close(self) -> None:
        pass


class FakeRecorder:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.frames: list[Frame] = []
        self.closed = False
        self.accepts: Callable[[Frame], bool] = lambda _: True

    def write(self, frame: Frame) -> bool:
        if not self.accepts(frame):
            return False
        self.frames.append(frame)
        return True

    def close(self) -> None:
        self.closed = True


class Harness:
    """Feeds a fake live source through the tee and the recorder, as live mode does."""

    def __init__(self, seconds: float, clock: Callable[[int], float] = steady_clock) -> None:
        self.tee = RecordingTee(FakeSource(seconds, clock))
        self.samples: list[tuple[float, RecordingStatus]] = []  # once a second
        self.recorders: list[FakeRecorder] = []
        self.submitted: list[AnalyzeVideoRequest] = []
        self.discarded: list[Path] = []
        self.accepts: Callable[[Frame], bool] = lambda _: True
        self.recorder = LiveRecorder(self.tee, self._new, self._submit, self.discarded.append)

    def _new(self, info: SourceInfo) -> FakeRecorder:
        r = FakeRecorder(Path(f"clip-{len(self.recorders)}.mp4"))
        r.accepts = self.accepts
        self.recorders.append(r)
        return r

    def _submit(self, request: AnalyzeVideoRequest) -> str:
        self.submitted.append(request)
        return "job-1"

    def run(self, cadence: float | None = 90.0, stop_at: float | None = None) -> None:
        for frame in self.tee.frames():
            # Same order as live mode: the frame time first, then a summary for that frame.
            self.recorder.on_frame(frame.ts_source)
            if frame.frame_id % int(FPS) == 0:  # a summary about once a second
                self.recorder.on_summary(replace(SUMMARY, cadence_rpm=cadence or float("nan")))
                self.samples.append((frame.ts_source, self.recorder.status()))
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
    assert status.error == "recording_too_short"
    assert h.discarded == [h.recorders[0].path]
    assert h.submitted == []


@pytest.mark.parametrize("kept_s", [0.0, 5.0])
def test_a_recording_without_enough_images_is_not_analysed(kept_s: float) -> None:
    h = Harness(seconds=20.0)
    h.accepts = lambda frame: frame.ts_source < kept_s  # the recorder refuses the others
    h.recorder.arm(RecordingRequest(auto_start=False, duration_s=15.0))
    h.run()
    status = h.recorder.status()
    assert status.state is RecordingState.FAILED
    assert status.error == "recording_incomplete"
    assert h.discarded == [h.recorders[0].path]
    assert h.submitted == []


def test_no_cadence_never_starts_and_cancel() -> None:
    h = Harness(seconds=10.0)
    h.recorder.arm(RecordingRequest())
    h.run(cadence=None)
    assert h.recorder.status().state is RecordingState.ARMED
    assert h.recorders == []
    assert h.recorder.cancel().state is RecordingState.IDLE
    assert h.recorder.status().delay_s == 0.0  # no start delay unless asked


def test_idle_status_has_no_countdown() -> None:
    status = Harness(seconds=1.0).recorder.status()
    assert status.state is RecordingState.IDLE
    assert status.delay_s == 0.0
    assert status.starts_in_s is None


def test_countdown_then_auto_start_on_an_already_steady_cadence() -> None:
    h = Harness(seconds=30.0)
    request = RecordingRequest(auto_start=True, duration_s=12.0, delay_s=8.0)
    status = h.recorder.arm(request)
    assert status.state is RecordingState.COUNTDOWN
    assert status.delay_s == 8.0
    assert status.starts_in_s == 8.0
    with pytest.raises(ConflictError):
        h.recorder.arm(request)
    h.run()
    assert h.recorder.status().state is RecordingState.SUBMITTED
    assert h.recorder.status().starts_in_s is None
    counting = [(ts, st) for ts, st in h.samples if st.state is RecordingState.COUNTDOWN]
    assert [ts for ts, _ in counting] == pytest.approx([0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0])
    left = [st.starts_in_s for _, st in counting]
    assert left == pytest.approx([8.0, 7.0, 6.0, 5.0, 4.0, 3.0, 2.0, 1.0], abs=1e-6)
    # The gate kept listening during the countdown: the summary on the very frame the delay
    # ends (ts = 8 s) starts the recording, the next frame is the first one written.
    (sent,) = h.submitted
    assert sent.timestamps is not None
    assert 8.0 < sent.timestamps[0] < 8.0 + 1 / FPS + 1e-6


def test_countdown_then_manual_start_begins_after_the_delay() -> None:
    h = Harness(seconds=20.0)
    h.recorder.arm(RecordingRequest(auto_start=False, duration_s=12.0, delay_s=3.0))
    h.run()
    (sent,) = h.submitted
    assert sent.timestamps is not None
    assert sent.timestamps[0] == pytest.approx(3.0 + 1 / FPS, abs=1e-6)


def test_countdown_then_unsteady_cadence_keeps_waiting() -> None:
    h = Harness(seconds=5.0)
    h.recorder.arm(RecordingRequest(delay_s=2.0))
    h.run(cadence=None)
    states = [st.state for _, st in h.samples]
    assert states[:2] == [RecordingState.COUNTDOWN, RecordingState.COUNTDOWN]
    assert set(states[2:]) == {RecordingState.ARMED}
    assert h.recorders == []


@pytest.mark.parametrize("stop", ["cancel", "stop"])
def test_cancel_and_stop_during_countdown(stop: str) -> None:
    h = Harness(seconds=10.0)
    h.recorder.arm(RecordingRequest(delay_s=10.0))
    h.run(stop_at=None)  # 10 s of frames: never reaches the end of the delay
    assert h.recorder.status().state is RecordingState.COUNTDOWN
    status = h.recorder.cancel() if stop == "cancel" else h.recorder.stop()
    assert status.state is RecordingState.IDLE
    assert status.starts_in_s is None
    assert h.recorders == []
    assert h.recorder.arm(RecordingRequest(auto_start=False)).delay_s == 0.0  # arming again works


def _reset_at_2s(i: int) -> float:
    return (i - 60) / FPS if i >= 60 else i / FPS  # a phone reconnect restarts the clock


def _jump_at_2s(i: int) -> float:
    return i / FPS + (100.0 if i >= 60 else 0.0)  # a clock that leaps forward


@pytest.mark.parametrize("clock", [_reset_at_2s, _jump_at_2s])
def test_countdown_counts_frames_through_a_source_clock_reset(
    clock: Callable[[int], float],
) -> None:
    h = Harness(seconds=20.0, clock=clock)
    h.recorder.arm(RecordingRequest(auto_start=False, duration_s=10.0, delay_s=5.0))
    h.run()
    (clip,) = h.recorders
    # About 5 s of frames after arming (one gap lost or capped at MAX_FRAME_GAP_S).
    first = clip.frames[0].frame_id
    assert 5.0 * FPS - MAX_FRAME_GAP_S * FPS <= first <= 5.0 * FPS + 2
