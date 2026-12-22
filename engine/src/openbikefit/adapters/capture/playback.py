# pyright: reportUnknownMemberType=false
# (cv2 ships no complete type information)
"""Playback copies written with OpenCV in WebM (issue #42).

VP8 through libvpx (BSD licence), bundled with the OpenCV wheels: webviews play it (Chromium /
WebView2, WebKit) and no GPL encoder is involved. FFmpeg prints a harmless "tag VP80 is not
supported with codec id 139" warning when the file is opened. VP9 is tried when VP8 is missing.

Warping and encoding run on a worker thread behind a short queue, so that decoding the next
frame (or running the pose model) overlaps the encoder; OpenCV releases the GIL meanwhile.
"""

from __future__ import annotations

import logging
import queue
import threading
import uuid
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray

from openbikefit.application.ports import PlaybackFormat

log = logging.getLogger(__name__)

FOURCCS = ("VP80", "VP90")
QUEUE_FRAMES = 8  # frames waiting for the encoder; bounds the memory held

_Item = tuple[NDArray[np.uint8], NDArray[np.float64]] | None


class OpenCvPlaybackEncoder:
    """Implements :class:`~openbikefit.application.ports.PlaybackEncoder`."""

    def __init__(self, directory: Path, fmt: PlaybackFormat) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self._path = directory / f"playback-{uuid.uuid4().hex}.webm"
        self._size = (fmt.width, fmt.height)
        self._writer = self._open(fmt)
        self._queue: queue.Queue[_Item] = queue.Queue(maxsize=QUEUE_FRAMES)
        self._error: Exception | None = None
        self._closed = False
        self._thread = threading.Thread(target=self._work, name="obf-playback", daemon=True)
        self._thread.start()

    def _open(self, fmt: PlaybackFormat) -> cv2.VideoWriter:
        for code in FOURCCS:
            writer = cv2.VideoWriter(
                str(self._path), cv2.VideoWriter.fourcc(*code), fmt.fps, self._size
            )
            if writer.isOpened():
                return writer
            writer.release()
            log.warning("no %s encoder in this OpenCV build", code)
        self._path.unlink(missing_ok=True)
        raise OSError("no WebM encoder (VP8 or VP9) in this OpenCV build")

    def _work(self) -> None:
        while (item := self._queue.get()) is not None:
            if self._error is not None:
                continue  # drain: the producer learns about the error at its next write
            image, matrix = item
            try:
                warped = cv2.warpAffine(
                    image, matrix, self._size, flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0)
                )
                self._writer.write(warped)
            except cv2.error as e:
                self._error = e

    def write(self, image: NDArray[np.uint8], matrix: NDArray[np.float64]) -> None:
        if self._error is not None:
            raise OSError(f"cannot write the playback video: {self._error}") from self._error
        self._queue.put((image, matrix))

    def _close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._queue.put(None)
        self._thread.join()
        self._writer.release()

    def finish(self) -> Path:
        self._close()
        if self._error is not None:
            self._path.unlink(missing_ok=True)
            raise OSError(f"cannot write the playback video: {self._error}") from self._error
        return self._path

    def abort(self) -> None:
        self._close()
        self._path.unlink(missing_ok=True)
