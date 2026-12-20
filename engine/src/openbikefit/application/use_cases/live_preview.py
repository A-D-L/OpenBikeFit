"""Live mode (issue #19): indicative values only, never recommendations (ARCHITECTURE.md D11)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass

from openbikefit.application.pipeline import PipelineStep
from openbikefit.application.ports import FrameSource, PoseFrameProcessor
from openbikefit.application.runner import ResultSink, RunnerStats, ThreadedPipelineRunner
from openbikefit.domain.errors import ConflictError
from openbikefit.domain.skeleton import Side

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class LiveStatus:
    running: bool
    source: str | None
    stats: RunnerStats


class LivePreview:
    """``processor`` is a factory: the model is only loaded when live mode starts."""

    def __init__(
        self,
        open_source: Callable[[str], FrameSource],
        processor: Callable[[], PoseFrameProcessor],
        sink: ResultSink,
    ) -> None:
        self._open_source = open_source
        self._processor = processor
        self._sink = sink
        self._runner: ThreadedPipelineRunner | None = None
        self._source_name: str | None = None
        self._lock = threading.Lock()

    def start(self, source: str, side: Side | None = None) -> LiveStatus:
        with self._lock:
            if self._runner is not None and self._runner.running:
                raise ConflictError(f"live mode already running on {self._source_name}")
            frames = self._open_source(source)
            self._runner = ThreadedPipelineRunner(
                frames, PipelineStep(self._processor(), side=side), self._sink
            )
            self._source_name = source
            self._runner.start()
            log.info("live mode started on %s", source)
            return self._status()

    def stop(self) -> LiveStatus:
        with self._lock:
            if self._runner is not None:
                self._runner.stop()
                log.info("live mode stopped")
            return self._status()

    def status(self) -> LiveStatus:
        with self._lock:
            return self._status()

    def _status(self) -> LiveStatus:
        runner = self._runner
        if runner is None:
            return LiveStatus(False, None, RunnerStats())
        return LiveStatus(runner.running, self._source_name, runner.stats)
