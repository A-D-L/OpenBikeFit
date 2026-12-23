"""Live recordings written with OpenCV (MPEG-4 part 2: no GPL encoder involved)."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

import cv2

from openbikefit.application.ports import Frame, SourceInfo

log = logging.getLogger(__name__)

FOURCC = "mp4v"
DEFAULT_FPS = 30.0  # only the container's nominal rate: the analysis uses the real timestamps
SHAPE_TOLERANCE = 0.02  # relative aspect ratio: WebRTC rounds the sizes it scales to


class OpenCvRecorder:
    """One recording. The first frame written decides its shape, not what the camera announced
    when live mode started: a phone gets turned, and WebRTC adapts the resolution to the network.
    """

    def __init__(self, directory: Path, info: SourceInfo) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self._path = directory / f"live-{uuid.uuid4().hex}.mp4"
        self._announced_side = max(info.width, info.height)
        self._fps = info.fps if info.fps > 0 else DEFAULT_FPS
        self._size = (0, 0)
        self._writer: cv2.VideoWriter | None = None  # opened by the first frame
        self._failed = False
        self._skipped = 0

    @property
    def path(self) -> Path:
        return self._path

    def write(self, frame: Frame) -> bool:
        h, w = frame.image.shape[:2]
        if self._writer is None and not self._open(w, h):
            return False
        if not _same_shape((w, h), self._size):
            self._skipped += 1  # turned mid-recording: stretching it would distort the angles
            return False
        assert self._writer is not None
        image = frame.image
        if (w, h) != self._size:
            smaller = w > self._size[0]
            image = cv2.resize(
                image, self._size, interpolation=cv2.INTER_AREA if smaller else cv2.INTER_LINEAR
            )
        self._writer.write(image)
        return True

    def close(self) -> None:
        if self._writer is not None:
            self._writer.release()
        if self._skipped:
            log.warning("%d frames of another shape were left out of the recording", self._skipped)

    def _open(self, width: int, height: int) -> bool:
        if self._failed:
            return False
        # A recording that starts while the network is slow must not stay small to the end.
        scale = max(1.0, self._announced_side / max(width, height))
        self._size = (_even(width * scale), _even(height * scale))
        writer = cv2.VideoWriter(
            str(self._path), cv2.VideoWriter.fourcc(*FOURCC), self._fps, self._size
        )
        if not writer.isOpened():
            self._failed = True  # said once; the recording then ends as incomplete
            log.error("cannot write %s", self._path.name)
            return False
        log.info("recording at %dx%d (camera: %dx%d)", *self._size, width, height)
        self._writer = writer
        return True


def _even(pixels: float) -> int:
    return max(2, round(pixels / 2) * 2)


def _same_shape(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return abs((a[0] / a[1]) / (b[0] / b[1]) - 1.0) <= SHAPE_TOLERANCE


def discard_recording(path: Path) -> None:
    path.unlink(missing_ok=True)
