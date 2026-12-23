"""Reference recording from live mode (issue #19, maquette Recording).

An optional start delay (issue #43) first gives the rider time to get on the bike; it is counted
on the source clock, like the recording itself. Then the rider pedals; once the cadence has been
steady for a few seconds the recording starts by itself (or at once, on request), lasts
``duration_s`` and is then analysed like an imported video, at reference precision. Every
captured frame is written, before live mode drops any, with its source timestamp: the analysis
uses those, never a nominal frame rate.
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from enum import StrEnum
from itertools import pairwise
from pathlib import Path

from openbikefit.application.ports import Frame, FrameRecorder, FrameSource, SourceInfo
from openbikefit.application.use_cases.analyze_video import AnalyzeVideoRequest
from openbikefit.domain.analysis import AnalysisResult
from openbikefit.domain.errors import ConflictError, InsufficientDataError

log = logging.getLogger(__name__)

RECORD_DURATION_S = 30.0
MIN_RECORD_S = 10.0  # shorter recordings cannot give a reliable median (spike S7)
STEADY_FOR_S = 5.0
STEADY_TOLERANCE_RPM = 6.0
MIN_CADENCE_RPM = 40.0
START_DELAY_S = 10.0  # default time to get on the bike before recording (issue #43)
MAX_START_DELAY_S = 60.0
# Longest gap between two frames counted towards the start delay: a source clock that jumps
# (phone reconnect, new RTP track) must neither end the countdown at once nor freeze it.
MAX_FRAME_GAP_S = 1.0
# Frames may miss at the edges of a recording; beyond that, too little was written to analyse.
MISSING_TOLERANCE_S = 1.0
# Failure codes: the interface translates them.
ERROR_TOO_SHORT = "recording_too_short"
ERROR_INCOMPLETE = "recording_incomplete"
_TIME_EPSILON_S = 1e-6  # summed frame gaps carry float rounding


class RecordingState(StrEnum):
    IDLE = "idle"
    COUNTDOWN = "countdown"  # start delay: time for the rider to get on the bike
    ARMED = "armed"  # waiting for a steady cadence
    RECORDING = "recording"
    SUBMITTED = "submitted"  # handed over to the reference analysis
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class RecordingRequest:
    auto_start: bool = True
    duration_s: float = RECORD_DURATION_S
    # Time to get on the bike first. Neutral here; the API and the interface default to
    # START_DELAY_S.
    delay_s: float = 0.0
    # View, profile, scale, session…: the recorded file and its timestamps are filled in.
    analysis: AnalyzeVideoRequest = field(default_factory=lambda: AnalyzeVideoRequest(Path()))


@dataclass(frozen=True, slots=True)
class RecordingStatus:
    state: RecordingState
    auto_start: bool = False
    duration_s: float = RECORD_DURATION_S
    elapsed_s: float = 0.0
    delay_s: float = 0.0  # start delay of the current (or last) request
    starts_in_s: float | None = None  # seconds left before the start delay ends (countdown only)
    frames: int = 0
    cadence_rpm: float | None = None
    job_id: str | None = None
    error: str | None = None


class CadenceGate:
    """True once the cadence has stayed within a narrow band for ``steady_s`` seconds."""

    def __init__(
        self,
        steady_s: float = STEADY_FOR_S,
        tolerance_rpm: float = STEADY_TOLERANCE_RPM,
        min_rpm: float = MIN_CADENCE_RPM,
    ) -> None:
        self._steady_s = steady_s
        self._tolerance = tolerance_rpm
        self._min = min_rpm
        self._history: deque[tuple[float, float]] = deque()

    def push(self, ts: float, cadence_rpm: float | None) -> bool:
        if cadence_rpm is None or cadence_rpm < self._min:
            self._history.clear()
            return False
        self._history.append((ts, cadence_rpm))
        while self._history and self._history[0][0] < ts - self._steady_s:
            self._history.popleft()
        values = [c for _, c in self._history]
        span = ts - self._history[0][0]
        # Summaries come about once a second: "steady for 5 s" = the last 5 s all agree.
        return span >= self._steady_s - 1.0 and max(values) - min(values) <= self._tolerance

    def reset(self) -> None:
        self._history.clear()


class RecordingTee:
    """Frame source wrapper: while recording, every captured frame also goes to the recorder."""

    def __init__(self, source: FrameSource) -> None:
        self._source = source
        self._lock = threading.Lock()
        self._recorder: FrameRecorder | None = None
        self._timestamps: list[float] = []
        self._ups: list[tuple[float, float]] = []  # the camera's vertical, while recording

    @property
    def info(self) -> SourceInfo:
        return self._source.info

    def frames(self) -> Iterator[Frame]:
        for frame in self._source.frames():
            with self._lock:
                newer = not self._timestamps or frame.ts_source > self._timestamps[-1]
                if self._recorder is not None and newer and self._recorder.write(frame):
                    self._timestamps.append(frame.ts_source)
                    if frame.up is not None:
                        self._ups.append(frame.up)
            yield frame

    def close(self) -> None:
        self.stop()
        self._source.close()

    def start(self, recorder: FrameRecorder) -> None:
        with self._lock:
            if self._recorder is not None:
                raise ConflictError("already recording")
            self._recorder = recorder
            self._timestamps = []
            self._ups = []

    def stop(self) -> tuple[Path, tuple[float, ...]] | None:
        with self._lock:
            recorder, self._recorder = self._recorder, None
            timestamps, self._timestamps = tuple(self._timestamps), []
        if recorder is None:
            return None
        recorder.close()
        return recorder.path, timestamps

    @property
    def camera_up(self) -> tuple[float, float] | None:
        """Median vertical of the camera over the recording (a phone on a stand barely moves)."""
        with self._lock:
            if not self._ups:
                return None
            xs = sorted(u[0] for u in self._ups)
            ys = sorted(u[1] for u in self._ups)
            return xs[len(xs) // 2], ys[len(ys) // 2]

    @property
    def frames_written(self) -> int:
        with self._lock:
            return len(self._timestamps)


class LiveRecorder:
    """State machine of one recording; driven by the live results (frame times, summaries)."""

    def __init__(
        self,
        tee: RecordingTee,
        new_recorder: Callable[[SourceInfo], FrameRecorder],
        submit: Callable[[AnalyzeVideoRequest], str],
        discard: Callable[[Path], None],
    ) -> None:
        self._tee = tee
        self._new_recorder = new_recorder
        self._submit = submit
        self._discard = discard
        self._gate = CadenceGate()
        self._lock = threading.Lock()
        self._request = RecordingRequest()
        self._state = RecordingState.IDLE
        self._start_ts: float | None = None
        self._last_ts = 0.0
        # Start delay, as the sum of the gaps between frames (robust to a source clock reset).
        self._countdown_elapsed = 0.0
        self._countdown_ts: float | None = None
        self._cadence: float | None = None
        self._job_id: str | None = None
        self._error: str | None = None
        self._final_elapsed = 0.0

    def arm(self, request: RecordingRequest) -> RecordingStatus:
        with self._lock:
            if self._state in _PENDING:
                raise ConflictError("a recording is already in progress")
            self._request = request
            self._gate.reset()
            self._job_id = self._error = None
            self._final_elapsed = 0.0
            log.info(
                "recording armed: start delay %.0f s, auto start %s",
                request.delay_s,
                request.auto_start,
            )
            if request.delay_s > 0:
                self._countdown_elapsed = 0.0
                self._countdown_ts = None  # the first frame after arming starts the count
                self._state = RecordingState.COUNTDOWN
            else:
                self._after_delay()
            return self._status()

    def stop(self) -> RecordingStatus:
        """Ends the recording now: analysed if long enough, discarded otherwise."""
        with self._lock:
            if self._state is RecordingState.RECORDING:
                self._finish()
            elif self._state in (RecordingState.COUNTDOWN, RecordingState.ARMED):
                self._state = RecordingState.IDLE
            return self._status()

    def cancel(self) -> RecordingStatus:
        with self._lock:
            if self._state is RecordingState.RECORDING:
                clip = self._tee.stop()
                if clip is not None:
                    self._discard(clip[0])
            if self._state in _PENDING:
                self._state = RecordingState.IDLE
            return self._status()

    def on_frame(self, ts: float) -> None:
        with self._lock:
            self._last_ts = ts
            if self._state is RecordingState.COUNTDOWN:
                self._count_down(ts)
            if self._state is RecordingState.RECORDING and self._start_ts is None:
                self._start_ts = ts  # the first frame after a manual start
            if (
                self._state is RecordingState.RECORDING
                and self._start_ts is not None
                and ts - self._start_ts >= self._request.duration_s
            ):
                self._finish()

    def on_summary(self, summary: AnalysisResult) -> None:
        with self._lock:
            self._cadence = summary.cadence_rpm
            if not self._feeds_gate():
                return
            # The gate also listens during the countdown: a rider already pedalling steadily
            # when it ends starts at once instead of 5 s later.
            steady = self._gate.push(self._last_ts, summary.cadence_rpm)
            if steady and self._state is RecordingState.ARMED:
                log.info("steady cadence (%.0f rpm): recording starts", summary.cadence_rpm)
                self._begin()
                self._start_ts = self._last_ts

    def status(self) -> RecordingStatus:
        with self._lock:
            return self._status()

    # -- internals (lock held) --------------------------------------------------------------

    def _feeds_gate(self) -> bool:
        return self._state in (RecordingState.COUNTDOWN, RecordingState.ARMED)

    def _count_down(self, ts: float) -> None:
        if self._countdown_ts is not None:
            gap = ts - self._countdown_ts
            self._countdown_elapsed += min(max(gap, 0.0), MAX_FRAME_GAP_S)
        self._countdown_ts = ts
        if self._countdown_elapsed >= self._request.delay_s - _TIME_EPSILON_S:
            self._after_delay()

    def _after_delay(self) -> None:
        """Start delay over (or none): wait for a steady cadence, or record at once."""
        self._state = RecordingState.ARMED
        if self._request.auto_start:
            if self._request.delay_s > 0:
                log.info("start delay over: waiting for a steady cadence")
            return
        log.info("recording starts")
        self._begin()

    def _begin(self) -> None:
        self._tee.start(self._new_recorder(self._tee.info))
        self._start_ts = None
        self._state = RecordingState.RECORDING

    def _finish(self) -> None:
        elapsed = self._final_elapsed = self._elapsed()
        camera_up = self._tee.camera_up
        clip = self._tee.stop()
        if clip is None:
            self._state = RecordingState.IDLE
            return
        path, timestamps = clip
        if elapsed < MIN_RECORD_S:
            self._discard(path)
            self._fail(ERROR_TOO_SHORT, f"{elapsed:.0f} s, at least {MIN_RECORD_S:.0f} s")
            return
        written = _written_s(timestamps)
        if written < MIN_RECORD_S - MISSING_TOLERANCE_S:
            # The recorder left frames out (camera turned mid-recording, unwritable disk).
            self._discard(path)
            self._fail(ERROR_INCOMPLETE, f"{written:.0f} s of images over {elapsed:.0f} s")
            return
        try:
            request = replace(
                self._request.analysis,
                video_path=path,
                timestamps=timestamps,
                camera_up=camera_up,
                delete_source=True,
            )
            self._job_id = self._submit(request)
        except InsufficientDataError as e:
            self._discard(path)
            self._fail(str(e))
            return
        self._state = RecordingState.SUBMITTED

    def _fail(self, error: str, detail: str = "") -> None:
        log.warning("recording failed: %s %s", error, detail)
        self._error = error
        self._state = RecordingState.FAILED

    def _elapsed(self) -> float:
        if self._state is not RecordingState.RECORDING:
            return self._final_elapsed
        if self._start_ts is None:
            return 0.0
        return max(0.0, self._last_ts - self._start_ts)

    def _status(self) -> RecordingStatus:
        return RecordingStatus(
            state=self._state,
            auto_start=self._request.auto_start,
            duration_s=self._request.duration_s,
            elapsed_s=self._elapsed(),
            delay_s=self._request.delay_s,
            starts_in_s=self._starts_in(),
            frames=self._tee.frames_written,
            cadence_rpm=self._cadence,
            job_id=self._job_id,
            error=self._error,
        )

    def _starts_in(self) -> float | None:
        if self._state is not RecordingState.COUNTDOWN:
            return None
        return max(0.0, self._request.delay_s - self._countdown_elapsed)


def _written_s(timestamps: tuple[float, ...]) -> float:
    """Seconds actually covered by written frames (a long gap counts for one second at most)."""
    return sum(min(b - a, MAX_FRAME_GAP_S) for a, b in pairwise(timestamps))


_PENDING = (RecordingState.COUNTDOWN, RecordingState.ARMED, RecordingState.RECORDING)
