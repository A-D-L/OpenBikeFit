"""Still frames from a video file, for calibration (issue #13) and thumbnails."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2

from openbikefit.domain.errors import NotFoundError

JPEG_QUALITY = 90
MS_PER_S = 1000.0


@dataclass(frozen=True, slots=True)
class StillFrame:
    jpeg: bytes
    width: int
    height: int
    ts_s: float
    duration_s: float | None


def read_frame(path: Path, t_s: float = 0.0) -> StillFrame:
    """The frame at ``t_s`` seconds (clamped to the video), as JPEG in source pixels."""
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise NotFoundError(f"cannot open video {path.name}")
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        duration = count / fps if fps > 0 and count > 0 else None
        target = max(0.0, t_s)
        if duration is not None:
            target = min(target, max(0.0, duration - 1.0 / fps))
        if target > 0:
            cap.set(cv2.CAP_PROP_POS_MSEC, target * MS_PER_S)
        ok, image = cap.read()
        if not ok:
            raise NotFoundError(f"no frame at {t_s:.2f} s in {path.name}")
        ts = float(cap.get(cv2.CAP_PROP_POS_MSEC)) / MS_PER_S
        encoded, buffer = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        if not encoded:
            raise NotFoundError("cannot encode the frame")
        height, width = image.shape[:2]
        return StillFrame(buffer.tobytes(), int(width), int(height), ts, duration)
    finally:
        cap.release()
