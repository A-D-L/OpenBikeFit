"""Frame sources: video file, webcam (OpenCV) and the synthetic camera."""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray

from openbikefit import simulation
from openbikefit.application.ports import Frame, SourceInfo
from openbikefit.domain.errors import NotFoundError
from openbikefit.domain.skeleton import BONES, Side

log = logging.getLogger(__name__)

WEBCAM_WIDTH = 1280
WEBCAM_HEIGHT = 720
WEBCAM_FPS = 30.0
MS_PER_S = 1000.0


class VideoFileSource:
    """Decodes a video file; ``ts_source`` comes from the container timestamps."""

    def __init__(self, path: Path, clock: Callable[[], float] = time.monotonic) -> None:
        self._path = path
        self._cap = cv2.VideoCapture(str(path))
        if not self._cap.isOpened():
            raise NotFoundError(f"cannot open video {path.name}")
        self._clock = clock
        count = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self._info = SourceInfo(
            width=int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
            height=int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            fps=float(self._cap.get(cv2.CAP_PROP_FPS) or 0.0),
            frame_count=count if count > 0 else None,
            device=f"file:{path.suffix.lower().lstrip('.')}",
        )

    @property
    def info(self) -> SourceInfo:
        return self._info

    def frames(self) -> Iterator[Frame]:
        i = 0
        fallback_dt = 1.0 / self._info.fps if self._info.fps > 0 else 1.0 / 30.0
        while True:
            ok, image = self._cap.read()
            if not ok:
                return
            ts_ms = float(self._cap.get(cv2.CAP_PROP_POS_MSEC))
            ts = ts_ms / MS_PER_S if ts_ms > 0 or i == 0 else i * fallback_dt
            yield Frame(
                np.asarray(image, dtype=np.uint8), ts, self._clock(), str(self._path.name), i
            )
            i += 1

    def close(self) -> None:
        self._cap.release()


class WebcamSource:
    """Local webcam. Time stamps come from the engine clock at capture."""

    def __init__(self, index: int = 0, clock: Callable[[], float] = time.monotonic) -> None:
        self._index = index
        self._clock = clock
        self._cap = cv2.VideoCapture(index)
        if not self._cap.isOpened():
            raise NotFoundError(f"webcam {index} is not available")
        self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, WEBCAM_WIDTH)
        self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, WEBCAM_HEIGHT)
        self._cap.set(cv2.CAP_PROP_FPS, WEBCAM_FPS)
        self._closed = False
        self._info = SourceInfo(
            width=int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
            height=int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            fps=float(self._cap.get(cv2.CAP_PROP_FPS) or WEBCAM_FPS),
            frame_count=None,
            device=f"webcam:{index}",
        )

    @property
    def info(self) -> SourceInfo:
        return self._info

    def frames(self) -> Iterator[Frame]:
        i = 0
        start = self._clock()
        while not self._closed:
            ok, image = self._cap.read()
            if not ok:
                return
            now = self._clock()
            yield Frame(
                np.asarray(image, dtype=np.uint8), now - start, now, f"webcam:{self._index}", i
            )
            i += 1

    def close(self) -> None:
        self._closed = True
        self._cap.release()


def render_rider(
    t: float,
    width: int,
    height: int,
    geometry: simulation.RiderGeometry,
    motion: simulation.Motion,
    near: Side = "left",
) -> NDArray[np.uint8]:
    """Draw the synthetic rider as a stick figure (BGR), in the simulation's pixel space."""
    image = np.full((height, width, 3), 32, dtype=np.uint8)
    pose = simulation.pose_at(t, geometry, motion, near)
    bb = np.array(geometry.bottom_bracket)
    cv2.circle(image, (int(bb[0]), int(bb[1])), int(geometry.crank), (70, 70, 70), 2)
    for a, b in BONES:
        pa, pb = pose.xy[a], pose.xy[b]
        if np.isnan(pa).any() or np.isnan(pb).any():
            continue
        colour = (220, 220, 220) if min(pose.conf[a], pose.conf[b]) > 0.5 else (90, 90, 90)
        cv2.line(image, (int(pa[0]), int(pa[1])), (int(pb[0]), int(pb[1])), colour, 6)
    return image


class SyntheticSource:
    """A pedalling stick figure at a fixed frame rate, in real time or as fast as possible.

    Images use the simulation's pixel space, so :class:`SimulatedPoseProcessor` poses line up.
    """

    def __init__(
        self,
        duration_s: float | None = None,
        fps: float = 30.0,
        width: int = 1600,
        height: int = 1200,
        realtime: bool = True,
        geometry: simulation.RiderGeometry | None = None,
        motion: simulation.Motion | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._duration = duration_s
        self._fps = fps
        self._w, self._h = width, height
        self._realtime = realtime
        self._g = geometry or simulation.RiderGeometry()
        self._m = motion or simulation.Motion()
        self._clock = clock
        self._sleep = sleep
        self._closed = False

    @property
    def info(self) -> SourceInfo:
        count = None if self._duration is None else math.floor(self._duration * self._fps)
        return SourceInfo(self._w, self._h, self._fps, count, "synthetic")

    def frames(self) -> Iterator[Frame]:
        i = 0
        start = self._clock()
        while not self._closed:
            t = i / self._fps
            if self._duration is not None and t >= self._duration:
                return
            if self._realtime:
                delay = start + t - self._clock()
                if delay > 0:
                    self._sleep(delay)
            image = render_rider(t, self._w, self._h, self._g, self._m)
            yield Frame(image, t, self._clock(), "synthetic", i)
            i += 1

    def close(self) -> None:
        self._closed = True
