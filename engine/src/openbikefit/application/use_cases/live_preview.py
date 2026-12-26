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
from openbikefit.application.smooth_preview import FrameTap, SmoothPreview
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
        shrink: Callable[[Frame], Frame] | None = None,
        may_process: Callable[[], bool] = lambda: True,
    ) -> None:
        """``shrink`` turns on the smooth preview (every frame, slightly late): see
        :mod:`openbikefit.application.smooth_preview`. Without it, analysed frames only."""
        self._open_source = open_source
        self._may_process = may_process
        self._shrink = shrink
        self._smooth: SmoothPreview | None = None
        self._processor = processor
        self._sink = sink
        self._profiles = profiles
        self._summary_sink = summary_sink
        self._recording_ports = recording
        self._recorder: LiveRecorder | None = None
        self._runner: ThreadedPipelineRunner | None = None
        self._source_name: str | None = None
        self._stop_reported = True  # the stats of a live session are logged once
        self._lock = threading.Lock()

    def start(
        self, source: str, side: Side | None = None, profile_id: str = DEFAULT_PROFILE
    ) -> LiveStatus:
        with self._lock:
            if self._runner is not None and self._runner.running:
                raise ConflictError(f"live mode already running on {self._source_name}")
            frames = RecordingTee(self._open_source(source))
            if self._smooth is not None:
                self._smooth.stop()
            self._smooth = (
                SmoothPreview(self._sink, self._shrink) if self._shrink is not None else None
            )
            ports = self._recording_ports
            self._recorder = (
                LiveRecorder(frames, ports.new_recorder, ports.submit, ports.discard)
                if ports
                else None
            )
            sink = self._with_summary(profile_id, side, self._recorder)
            tapped = FrameTap(frames, self._smooth.add_frame) if self._smooth else frames
            self._runner = ThreadedPipelineRunner(
                tapped,
                PipelineStep(self._processor(), side=side),
                sink,
                may_process=self._may_process,
            )
            self._source_name = source
            self._stop_reported = False
            if self._smooth is not None:
                self._smooth.start()
            self._runner.start()
            log.info("live mode started on %s", source)
            return self._status()

    def _with_summary(
        self, profile_id: str, side: Side | None, recorder: LiveRecorder | None
    ) -> ResultSink:
        smooth = self._smooth
        preview: ResultSink = self._sink
        if smooth is not None:

            def to_timeline(frame: Frame, result: FrameResult) -> None:
                smooth.add_result(result)  # the image itself is already in the timeline

            preview = to_timeline
        if self._profiles is None or self._summary_sink is None:
            return preview
        summariser = LiveSummariser(self._profiles(profile_id), side)
        publish = self._summary_sink

        def sink(frame: Frame, result: FrameResult) -> None:
            preview(frame, result)
            # Frame time first, then the summary of that same frame: the recorder leaves its
            # start delay in on_frame, so a summary on that frame can already start recording.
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
                if self._smooth is not None:
                    self._smooth.stop()
                if not self._stop_reported:
                    self._stop_reported = True
                    self._log_stop(self._runner.stats)
            return self._status()

    @staticmethod
    def _log_stop(s: RunnerStats) -> None:
        log.info(
            "live mode stopped: %d frames captured, %d analysed, %d dropped, %d errors",
            s.captured,
            s.processed,
            s.dropped,
            s.errors,
        )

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
