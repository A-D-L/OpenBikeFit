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


class OpenCvRecorder:
    def __init__(self, directory: Path, info: SourceInfo) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self._path = directory / f"live-{uuid.uuid4().hex}.mp4"
        self._size = (info.width, info.height)
        fps = info.fps if info.fps > 0 else DEFAULT_FPS
        self._writer = cv2.VideoWriter(
            str(self._path),
            cv2.VideoWriter.fourcc(*FOURCC),
            fps,
            self._size,
        )
        if not self._writer.isOpened():
            raise OSError(f"cannot write {self._path.name}")
        self._skipped = 0

    @property
    def path(self) -> Path:
        return self._path

    def write(self, frame: Frame) -> bool:
        h, w = frame.image.shape[:2]
        if (w, h) != self._size:
            self._skipped += 1  # the camera changed resolution mid-recording
            return False
        self._writer.write(frame.image)
        return True

    def close(self) -> None:
        self._writer.release()
        if self._skipped:
            log.warning("%d frames of another size were left out of the recording", self._skipped)


def discard_recording(path: Path) -> None:
    path.unlink(missing_ok=True)
