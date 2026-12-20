"""Live mode (issue #19): indicative values only, never recommendations (ARCHITECTURE.md D11)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from openbikefit.application.pipeline import FrameResult, PipelineStep
from openbikefit.application.ports import (
    Frame,
    FrameRecorder,
    FrameSource,
    PoseFrameProcessor,
    SourceInfo,
)
from openbikefit.application.runner import ResultSink, RunnerStats, ThreadedPipelineRunner
from openbikefit.application.use_cases.analyze_video import AnalyzeVideoRequest
from openbikefit.application.use_cases.live_recording import (
    LiveRecorder,
    RecordingRequest,
    RecordingState,
    RecordingStatus,
    RecordingTee,
)
from openbikefit.application.use_cases.live_summary import LiveSummariser
from openbikefit.domain.analysis import AnalysisResult
from openbikefit.domain.errors import ConflictError, UnavailableError
from openbikefit.domain.fit import Profile
from openbikefit.domain.skeleton import Side

SummarySink = Callable[[AnalysisResult], None]


@dataclass(frozen=True, slots=True)
class RecordingPorts:
    """What a reference recording needs: somewhere to write, and the analysis to hand over to."""

    new_recorder: Callable[[SourceInfo], FrameRecorder]
    submit: Callable[[AnalyzeVideoRequest], str]  # returns the analysis job id
    discard: Callable[[Path], None]


DEFAULT_PROFILE = "road-endurance"

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class LiveStatus:
    running: bool
    source: str | None
    stats: RunnerStats
    recording: RecordingStatus = field(default_factory=lambda: RecordingStatus(RecordingState.IDLE))


class LivePreview:
    """``processor`` is a factory: the model is only loaded when live mode starts."""

    def __init__(
        self,
        open_source: Callable[[str], FrameSource],
        processor: Callable[[], PoseFrameProcessor],
        sink: ResultSink,
        profiles: Callable[[str], Profile] | None = None,
        summary_sink: SummarySink | None = None,
        recording: RecordingPorts | None = None,
    ) -> None:
        self._open_source = open_source
        self._processor = processor
        self._sink = sink
        self._profiles = profiles
        self._summary_sink = summary_sink
        self._recording_ports = recording
        self._recorder: LiveRecorder | None = None
        self._runner: ThreadedPipelineRunner | None = None
        self._source_name: str | None = None
        self._lock = threading.Lock()

    def start(
        self, source: str, side: Side | None = None, profile_id: str = DEFAULT_PROFILE
    ) -> LiveStatus:
        with self._lock:
            if self._runner is not None and self._runner.running:
                raise ConflictError(f"live mode already running on {self._source_name}")
            frames = RecordingTee(self._open_source(source))
            ports = self._recording_ports
            self._recorder = (
                LiveRecorder(frames, ports.new_recorder, ports.submit, ports.discard)
                if ports
                else None
            )
            sink = self._with_summary(profile_id, side, self._recorder)
            self._runner = ThreadedPipelineRunner(
                frames, PipelineStep(self._processor(), side=side), sink
            )
            self._source_name = source
            self._runner.start()
            log.info("live mode started on %s", source)
            return self._status()

    def _with_summary(
        self, profile_id: str, side: Side | None, recorder: LiveRecorder | None
    ) -> ResultSink:
        if self._profiles is None or self._summary_sink is None:
            return self._sink
        summariser = LiveSummariser(self._profiles(profile_id), side)
        preview, publish = self._sink, self._summary_sink

        def sink(frame: Frame, result: FrameResult) -> None:
            preview(frame, result)
            if recorder is not None:
                recorder.on_frame(result.ts_source)
            summary = summariser.push(result)
            if summary is not None:
                publish(summary)
                if recorder is not None:
                    recorder.on_summary(summary)

        return sink

    # recording -----------------------------------------------------------------------------

    def record(self, request: RecordingRequest) -> LiveStatus:
        with self._lock:
            self._live_recorder().arm(request)
            return self._status()

    def stop_recording(self) -> LiveStatus:
        with self._lock:
            self._live_recorder().stop()
            return self._status()

    def cancel_recording(self) -> LiveStatus:
        with self._lock:
            self._live_recorder().cancel()
            return self._status()

    def _live_recorder(self) -> LiveRecorder:
        if self._recorder is None or self._runner is None or not self._runner.running:
            raise UnavailableError("start live mode before recording")
        return self._recorder

    def stop(self) -> LiveStatus:
        with self._lock:
            if self._recorder is not None:
                self._recorder.stop()  # what was recorded is kept, if long enough
            if self._runner is not None:
                self._runner.stop()
                s = self._runner.stats
                log.info(
                    "live mode stopped: %d frames captured, %d analysed, %d dropped, %d errors",
                    s.captured,
                    s.processed,
                    s.dropped,
                    s.errors,
                )
            return self._status()

    def status(self) -> LiveStatus:
        with self._lock:
            return self._status()

    def _status(self) -> LiveStatus:
        runner = self._runner
        if runner is None:
            return LiveStatus(False, None, RunnerStats())
        recording = (
            self._recorder.status() if self._recorder else RecordingStatus(RecordingState.IDLE)
        )
        return LiveStatus(runner.running, self._source_name, runner.stats, recording)
