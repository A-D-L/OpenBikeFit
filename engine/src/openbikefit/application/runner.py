"""Threaded executor for live sources (ARCHITECTURE.md §7).

A capture thread pulls frames into a one-slot buffer where the latest frame wins; a processing
thread runs the pipeline step on whatever is newest. A slow model therefore drops frames instead
of building up latency. The :class:`PipelineHost` boundary keeps the door open to a separate
process if spike S5 shows that threads are not enough.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from openbikefit.application.pipeline import FrameResult, PipelineStep
from openbikefit.application.ports import Frame, FrameSource

log = logging.getLogger(__name__)

JOIN_TIMEOUT_S = 5.0
STAND_ASIDE_POLL_S = 0.05


@dataclass
class RunnerStats:
    captured: int = 0
    processed: int = 0
    dropped: int = 0
    errors: int = 0


class LatestSlot:
    """Thread-safe single-item buffer: putting replaces the previous item."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._item: Frame | None = None
        self._closed = False

    def put(self, item: Frame) -> bool:
        """Store ``item``; return True if an unprocessed item was overwritten."""
        with self._cond:
            dropped = self._item is not None
            self._item = item
            self._cond.notify()
            return dropped

    def take(self, timeout: float) -> Frame | None:
        with self._cond:
            if self._item is None and not self._closed:
                self._cond.wait(timeout)
            item, self._item = self._item, None
            return item

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    @property
    def closed(self) -> bool:
        with self._cond:
            return self._closed and self._item is None


ResultSink = Callable[[Frame, FrameResult], None]


class PipelineHost(Protocol):
    def start(self) -> None: ...

    def stop(self) -> None: ...

    @property
    def running(self) -> bool: ...

    @property
    def stats(self) -> RunnerStats: ...


class ThreadedPipelineRunner:
    def __init__(
        self,
        source: FrameSource,
        step: PipelineStep,
        sink: ResultSink,
        clock: Callable[[], float] = time.monotonic,
        may_process: Callable[[], bool] = lambda: True,
    ) -> None:
        """``may_process``: False while the processor must stand aside; frames are then dropped,
        still captured (and recorded)."""
        self._may_process = may_process
        self._source = source
        self._step = step
        self._sink = sink
        self._clock = clock
        self._slot = LatestSlot()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._stats = RunnerStats()
        self._lock = threading.Lock()
        self._overrule_logged = False

    @property
    def stats(self) -> RunnerStats:
        with self._lock:
            return RunnerStats(**vars(self._stats))

    @property
    def running(self) -> bool:
        return any(t.is_alive() for t in self._threads)

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._step.reset()
        self._overrule_logged = False
        self._threads = [
            threading.Thread(target=self._capture, name="obf-capture", daemon=True),
            threading.Thread(target=self._process, name="obf-process", daemon=True),
        ]
        for t in self._threads:
            t.start()

    def stop(self) -> None:
        self._stop.set()
        self._slot.close()
        self._source.close()
        for t in self._threads:
            if t is not threading.current_thread():
                t.join(JOIN_TIMEOUT_S)

    def _capture(self) -> None:
        try:
            for frame in self._source.frames():
                if self._stop.is_set():
                    break
                dropped = self._slot.put(frame)
                with self._lock:
                    self._stats.captured += 1
                    self._stats.dropped += int(dropped)
        except Exception:
            log.exception("frame source failed")
            with self._lock:
                self._stats.errors += 1
        finally:
            self._slot.close()

    def _process(self) -> None:
        while not self._stop.is_set():
            if not self._may_process() and not self._slot.closed:
                self._stop.wait(STAND_ASIDE_POLL_S)
                continue
            frame = self._slot.take(timeout=0.2)
            if frame is None:
                if self._slot.closed:
                    break
                continue
            try:
                result = self._step.process(frame, self._clock())
                self._check_overrule()
                self._sink(frame, result)
                with self._lock:
                    self._stats.processed += 1
            except Exception:
                log.exception("pipeline step failed on frame %d", frame.frame_id)
                with self._lock:
                    self._stats.errors += 1

    def _check_overrule(self) -> None:
        """Log once when the rider's posture overrules the phone's vertical (issue #46)."""
        overruled = self._step.sensor_overruled
        if overruled is not None and not self._overrule_logged:
            self._overrule_logged = True
            log.warning("phone vertical overruled by posture: sensor %d, kept %d", *overruled)
