# pyright: reportUnknownMemberType=false
# (cv2 ships no complete type information)
"""Playback copies written in WebM (issue #42).

VP8 through libvpx (BSD licence): webviews play it (Chromium / WebView2, WebKit). PyAV (already
there for the phone link) gives access to libvpx's real-time settings, about ten times faster
than OpenCV's writer, whose settings cannot be changed (issue #64). OpenCV stays the fallback
when PyAV has no libvpx; FFmpeg then prints a harmless "tag VP80 is not supported with codec id
139" warning, and VP9 is tried when VP8 is missing.

Warping and encoding run on a worker thread behind a short queue, so that decoding the next
frame (or running the pose model) overlaps the encoder; OpenCV releases the GIL meanwhile.
"""

from __future__ import annotations

import logging
import queue
import threading
import uuid
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path
from typing import Any, Protocol

import av
import cv2
import numpy as np
from numpy.typing import NDArray

from openbikefit.application.ports import PlaybackEncoder, PlaybackFormat

log = logging.getLogger(__name__)

FOURCCS = ("VP80", "VP90")
QUEUE_FRAMES = 8  # frames waiting for the encoder; bounds the memory held

_Item = tuple[NDArray[np.uint8], NDArray[np.float64]] | None

# libvpx's real-time mode; measured in bench/results/speedup__*.json.
VP8_OPTIONS = {"deadline": "realtime", "cpu-used": "8"}
VP8_THREADS = 4
VP8_BITS_PER_PIXEL = 0.26  # about 4 Mbit/s for 540×960 at 30 fps


class VideoSink(Protocol):
    def write(self, image: NDArray[np.uint8]) -> None: ...

    def release(self) -> None: ...


class AvSink:
    def __init__(self, path: Path, fmt: PlaybackFormat) -> None:
        self._container = av.open(str(path), "w", format="webm")
        try:
            rate = Fraction(fmt.fps).limit_denominator(1000)
            stream: Any = self._container.add_stream("libvpx", rate=rate, options=VP8_OPTIONS)
        except Exception:
            self._container.close()
            raise
        codec = stream.codec_context
        codec.width, codec.height = fmt.width, fmt.height
        codec.pix_fmt = "yuv420p"
        codec.bit_rate = int(fmt.width * fmt.height * fmt.fps * VP8_BITS_PER_PIXEL)
        codec.thread_count = VP8_THREADS
        self._stream = stream

    def write(self, image: NDArray[np.uint8]) -> None:
        self._container.mux(self._stream.encode(av.VideoFrame.from_ndarray(image, format="bgr24")))

    def release(self) -> None:
        try:
            self._container.mux(self._stream.encode())
        finally:
            self._container.close()


class CvSink:
    def __init__(self, writer: cv2.VideoWriter) -> None:
        self._writer = writer

    def write(self, image: NDArray[np.uint8]) -> None:
        self._writer.write(image)

    def release(self) -> None:
        self._writer.release()


def _cv_sink(path: Path, fmt: PlaybackFormat) -> VideoSink:
    for code in FOURCCS:
        writer = cv2.VideoWriter(
            str(path), cv2.VideoWriter.fourcc(*code), fmt.fps, (fmt.width, fmt.height)
        )
        if writer.isOpened():
            return CvSink(writer)
        writer.release()
        log.warning("no %s encoder in this OpenCV build", code)
    path.unlink(missing_ok=True)
    raise OSError("no WebM encoder (VP8 or VP9) in this OpenCV build")


def _av_sink(path: Path, fmt: PlaybackFormat) -> VideoSink:
    return AvSink(path, fmt)


OpenSink = Callable[[Path, PlaybackFormat], VideoSink]
ENCODING_ERRORS = (cv2.error, av.FFmpegError, OSError, ValueError)  # pyright: ignore[reportPrivateImportUsage]


def open_playback_encoder(directory: Path, fmt: PlaybackFormat) -> PlaybackEncoder:
    try:
        return WebmEncoder(directory, fmt, _av_sink)
    except ENCODING_ERRORS as e:
        log.warning("no libvpx in PyAV (%s): the copy is written by OpenCV, slower", e)
        return WebmEncoder(directory, fmt, _cv_sink)


class WebmEncoder:
    """Implements :class:`~openbikefit.application.ports.PlaybackEncoder`."""

    def __init__(self, directory: Path, fmt: PlaybackFormat, open_sink: OpenSink) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self._path = directory / f"playback-{uuid.uuid4().hex}.webm"
        self._size = (fmt.width, fmt.height)
        try:
            self._writer = open_sink(self._path, fmt)
        except Exception:
            self._path.unlink(missing_ok=True)
            raise
        self._queue: queue.Queue[_Item] = queue.Queue(maxsize=QUEUE_FRAMES)
        self._error: Exception | None = None
        self._closed = False
        self._thread = threading.Thread(target=self._work, name="obf-playback", daemon=True)
        self._thread.start()

    def _work(self) -> None:
        while (item := self._queue.get()) is not None:
            if self._error is not None:
                continue  # drain: the producer learns about the error at its next write
            image, matrix = item
            try:
                warped = cv2.warpAffine(
                    image, matrix, self._size, flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0)
                )
                self._writer.write(np.asarray(warped, dtype=np.uint8))
            except ENCODING_ERRORS as e:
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
        try:
            self._writer.release()
        except ENCODING_ERRORS as e:
            self._error = self._error or e

    def finish(self) -> Path:
        self._close()
        if self._error is not None:
            self._path.unlink(missing_ok=True)
            raise OSError(f"cannot write the playback video: {self._error}") from self._error
        return self._path

    def abort(self) -> None:
        self._close()
        self._path.unlink(missing_ok=True)
