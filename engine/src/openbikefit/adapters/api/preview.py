"""Binary preview messages: ``uint32 LE header length | JSON header | JPEG`` (spike S6).

Image and skeleton travel in the same message, so the interface draws them in sync by
construction. Live angles go on the reliable event channel, throttled.
"""

from __future__ import annotations

import json
import struct
import time
from collections.abc import Callable

import cv2
import numpy as np

from openbikefit.adapters.api.hub import Hub
from openbikefit.adapters.api.schemas import (
    EventMessage,
    LiveAnglesEvent,
    LiveAnglesPayload,
    PreviewHeader,
)
from openbikefit.application.pipeline import FrameResult
from openbikefit.application.ports import Frame
from openbikefit.application.serialization import num, pose_to_list

PREVIEW_MAX_WIDTH = 960
JPEG_QUALITY = 75
ANGLES_EVENT_PERIOD_S = 0.2
HEADER_LENGTH = struct.Struct("<I")


def encode_preview(frame: Frame, result: FrameResult) -> bytes:
    image = frame.image
    ratio = min(1.0, PREVIEW_MAX_WIDTH / image.shape[1])
    if ratio < 1.0:
        image = cv2.resize(
            image,
            (int(image.shape[1] * ratio), int(image.shape[0] * ratio)),
            interpolation=cv2.INTER_AREA,
        )
    ok, jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise ValueError("JPEG encoding failed")
    header = PreviewHeader(
        frame_id=result.frame_id,
        ts_source=result.ts_source,
        width=result.width,
        height=result.height,
        jpeg_width=int(image.shape[1]),
        jpeg_height=int(image.shape[0]),
        side=result.side,
        points=pose_to_list(result.pose) if result.pose is not None else None,
        framing=[issue.value for issue in result.framing.issues] if result.framing else [],
    )
    raw = json.dumps(header.model_dump(), separators=(",", ":")).encode()
    return HEADER_LENGTH.pack(len(raw)) + raw + np.asarray(jpeg).tobytes()


def decode_preview(message: bytes) -> tuple[PreviewHeader, bytes]:
    (n,) = HEADER_LENGTH.unpack_from(message)
    start = HEADER_LENGTH.size
    header = PreviewHeader.model_validate_json(message[start : start + n])
    return header, message[start + n :]


class PreviewPublisher:
    """Runner sink: JPEG + skeleton to the preview hub, throttled angles to the event hub."""

    def __init__(
        self,
        preview: Hub[bytes],
        events: Hub[EventMessage],
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
    ) -> None:
        self._preview = preview
        self._events = events
        self._clock = clock
        self._wall = wall
        self._last_event = float("-inf")

    def __call__(self, frame: Frame, result: FrameResult) -> None:
        if self._preview.clients:
            self._preview.publish(encode_preview(frame, result))
        now = self._clock()
        if now - self._last_event >= ANGLES_EVENT_PERIOD_S:
            self._last_event = now
            self._events.publish(
                LiveAnglesEvent(
                    ts=self._wall(),
                    payload=LiveAnglesPayload(
                        frame_id=result.frame_id,
                        ts_source=result.ts_source,
                        side=result.side,
                        angles={k: num(v) for k, v in result.angles.items()},
                        latency_ms=result.latency_s * 1000.0,
                    ),
                )
            )
