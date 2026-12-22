"""Smooth live preview: every captured frame, shown a little late with an interpolated skeleton.

The pose model analyses only some frames (as many as the accelerator allows). Showing only those
makes a jerky preview. Instead every captured frame is kept (shrunk to preview size) and shown
``delay`` seconds after it arrived, once the analysed frames around it are known; its skeleton
is interpolated between them. The delay follows the model's latency. Display only: the
measurements still come from the analysed frames.
"""

from __future__ import annotations

import bisect
import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import replace

import numpy as np

from openbikefit.application.pipeline import FrameResult
from openbikefit.application.ports import Frame, FrameSource, SourceInfo
from openbikefit.domain.skeleton import Pose

log = logging.getLogger(__name__)

MIN_DELAY_S = 0.15
MAX_DELAY_S = 1.2
DELAY_MARGIN_S = 0.1  # on top of the slowest recent analysis
LATENCY_WINDOW = 30  # analysed frames over which the latency is watched
KEEP_RESULTS_S = 3.0
MAX_GAP_S = 0.5  # beyond this, an analysed frame says nothing about its neighbours
MAX_FRAMES = 90  # never hold more than this many frames (memory bound)
TICK_S = 0.005

PreviewSink = Callable[[Frame, FrameResult], None]


def interpolate(a: Pose, b: Pose, w: float) -> Pose:
    """Pose between ``a`` (w = 0) and ``b`` (w = 1); a point missing on one side keeps the other."""
    xy = a.xy + (b.xy - a.xy) * w
    xy = np.where(np.isfinite(xy), xy, np.where(np.isfinite(a.xy), a.xy, b.xy))
    return Pose(xy=xy, conf=np.minimum(a.conf, b.conf))


class PreviewTimeline:
    """Frames waiting to be shown and the analysed results around them. Not thread-safe."""

    def __init__(self) -> None:
        self._frames: deque[Frame] = deque()
        self._results: list[FrameResult] = []  # by ts_source
        self._latencies: deque[float] = deque(maxlen=LATENCY_WINDOW)

    @property
    def delay_s(self) -> float:
        slowest = max(self._latencies, default=0.0)
        return float(np.clip(slowest + DELAY_MARGIN_S, MIN_DELAY_S, MAX_DELAY_S))

    def add_frame(self, frame: Frame) -> None:
        if self._frames and frame.ts_source <= self._frames[-1].ts_source:
            return
        self._frames.append(frame)
        while len(self._frames) > MAX_FRAMES:
            self._frames.popleft()

    def add_result(self, result: FrameResult) -> None:
        self._latencies.append(result.latency_s)
        keys = [r.ts_source for r in self._results]
        self._results.insert(bisect.bisect(keys, result.ts_source), result)
        cutoff = result.ts_source - KEEP_RESULTS_S
        while self._results and self._results[0].ts_source < cutoff:
            self._results.pop(0)

    def next_due(self) -> float | None:
        """Engine time at which the oldest waiting frame is shown."""
        return self._frames[0].ts_arrival + self.delay_s if self._frames else None

    def due(self, now: float) -> list[tuple[Frame, FrameResult]]:
        """Frames to show at ``now``, each with its skeleton; frames before any result wait."""
        shown: list[tuple[Frame, FrameResult]] = []
        delay = self.delay_s
        while self._frames and self._frames[0].ts_arrival + delay <= now:
            frame = self._frames.popleft()
            result = self._result_for(frame)
            if result is not None:
                shown.append((frame, result))
        return shown

    def _result_for(self, frame: Frame) -> FrameResult | None:
        if not self._results:
            return None
        ts = frame.ts_source
        keys = [r.ts_source for r in self._results]
        i = bisect.bisect_left(keys, ts)
        before = self._results[i - 1] if i > 0 else None
        after = self._results[i] if i < len(self._results) else None
        nearest = min(
            (r for r in (before, after) if r is not None), key=lambda r: abs(r.ts_source - ts)
        )
        pose = nearest.pose if abs(nearest.ts_source - ts) <= MAX_GAP_S else None
        if (
            before is not None
            and after is not None
            and before.pose is not None
            and after.pose is not None
            and before.side == after.side
            and after.ts_source - before.ts_source <= MAX_GAP_S
        ):
            span = after.ts_source - before.ts_source
            w = (ts - before.ts_source) / span if span > 0 else 0.0
            pose = interpolate(before.pose, after.pose, w)
        return replace(
            nearest,
            frame_id=frame.frame_id,
            ts_source=ts,
            ts_arrival=frame.ts_arrival,
            pose=pose,
        )


class FrameTap:
    """Frame source wrapper: every captured frame also goes to ``on_frame``."""

    def __init__(self, source: FrameSource, on_frame: Callable[[Frame], None]) -> None:
        self._source = source
        self._on_frame = on_frame

    @property
    def info(self) -> SourceInfo:
        return self._source.info

    def frames(self) -> Iterator[Frame]:
        for frame in self._source.frames():
            self._on_frame(frame)
            yield frame

    def close(self) -> None:
        self._source.close()


class SmoothPreview:
    """Runs a :class:`PreviewTimeline` on its own thread and hands due frames to ``sink``."""

    def __init__(
        self,
        sink: PreviewSink,
        shrink: Callable[[Frame], Frame],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._sink = sink
        self._shrink = shrink
        self._clock = clock
        self._timeline = PreviewTimeline()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="obf-preview", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(1.0)

    def add_frame(self, frame: Frame) -> None:
        small = self._shrink(frame)
        with self._lock:
            self._timeline.add_frame(small)

    def add_result(self, result: FrameResult) -> None:
        with self._lock:
            self._timeline.add_result(result)

    def _run(self) -> None:
        while not self._stop.is_set():
            now = self._clock()
            with self._lock:
                due = self._timeline.due(now)
                next_due = self._timeline.next_due()
            for frame, result in due:
                try:
                    self._sink(frame, result)
                except Exception:
                    log.exception("preview frame failed")
            wait = TICK_S if next_due is None else min(0.05, max(0.0, next_due - self._clock()))
            self._stop.wait(wait)
