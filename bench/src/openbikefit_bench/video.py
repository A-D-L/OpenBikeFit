"""Video decoding with source timestamps, and controlled degradations for robustness tests."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray

Image = NDArray[np.uint8]  # BGR, OpenCV convention


@dataclass(frozen=True, slots=True)
class Frame:
    index: int
    ts: float  # seconds, from the container
    image: Image


def read_frames(path: str, max_seconds: float | None = None) -> Iterator[Frame]:
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise OSError(f"cannot open video {path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    index = 0
    try:
        while True:
            ok, image = cap.read()
            if not ok:
                break
            ts_ms = cap.get(cv2.CAP_PROP_POS_MSEC)
            ts = ts_ms / 1000.0 if ts_ms > 0 or index == 0 else index / fps
            if max_seconds is not None and ts > max_seconds:
                break
            yield Frame(index=index, ts=ts, image=image)
            index += 1
    finally:
        cap.release()


def downscale(height: int) -> Callable[[Image], Image]:
    def apply(image: Image) -> Image:
        h, w = image.shape[:2]
        if h <= height:
            return image
        return cv2.resize(image, (round(w * height / h), height), interpolation=cv2.INTER_AREA)

    return apply


def darken(factor: float) -> Callable[[Image], Image]:
    def apply(image: Image) -> Image:
        return cv2.convertScaleAbs(image, alpha=factor, beta=0)

    return apply


def jpeg(quality: int) -> Callable[[Image], Image]:
    def apply(image: Image) -> Image:
        ok, buf = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if not ok:
            raise RuntimeError("JPEG encoding failed")
        return cv2.imdecode(buf, cv2.IMREAD_COLOR)

    return apply


def identity(image: Image) -> Image:
    return image


PERTURBATIONS: dict[str, Callable[[Image], Image]] = {
    "original": identity,
    "720p": downscale(720),
    "480p": downscale(480),
    "dark40": darken(0.6),
    "jpeg40": jpeg(40),
}
