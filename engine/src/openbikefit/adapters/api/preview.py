"""Binary preview messages: ``uint32 LE header length | JSON header | JPEG`` (spike S6).

Image and skeleton travel in the same message, so the interface draws them in sync by
construction. Live angles go on the reliable event channel, throttled.
"""

from __future__ import annotations

import json
import struct
import time
from collections.abc import Callable
from dataclasses import replace

import cv2
import numpy as np

from openbikefit.adapters.api.hub import Hub
from openbikefit.adapters.api.schemas import (
    EventMessage,
    FindingOut,
    LiveAnglesEvent,
    LiveAnglesPayload,
    LiveMetricOut,
    LiveSummaryEvent,
    LiveSummaryPayload,
    PreviewHeader,
)
from openbikefit.application.pipeline import FrameResult
from openbikefit.application.ports import Frame
from openbikefit.application.serialization import finding_to_dict, num, pose_to_list
from openbikefit.domain.analysis import AnalysisResult
from openbikefit.domain.orientation import level_matrix, rotate_image

PREVIEW_MAX_WIDTH = 960
JPEG_QUALITY = 75
ANGLES_EVENT_PERIOD_S = 0.2
HEADER_LENGTH = struct.Struct("<I")


def shrink_for_preview(frame: Frame) -> Frame:
    """The frame at preview size (what the smooth preview keeps in memory)."""
    image = frame.image
    longest = max(image.shape[0], image.shape[1])
    ratio = PREVIEW_MAX_WIDTH / longest
    if ratio >= 1.0:
        return frame
    size = (int(image.shape[1] * ratio), int(image.shape[0] * ratio))
    small = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    return replace(frame, image=np.asarray(small, dtype=np.uint8))


def encode_preview(frame: Frame, result: FrameResult) -> bytes:
    image = rotate_image(frame.image, result.turns)  # shown upright and level, as measured
    if result.roll_deg:
        h, w = image.shape[:2]
        image = np.asarray(
            cv2.warpAffine(image, level_matrix(w, h, result.roll_deg), (w, h)), dtype=np.uint8
        )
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


def summary_payload(a: AnalysisResult) -> LiveSummaryPayload:
    """Indicative values only: the recommendations of ``a`` are deliberately left out."""
    return LiveSummaryPayload(
        side=a.side,
        window_s=a.duration_s,
        strokes=a.strokes,
        cadence_rpm=num(a.cadence_rpm),
        quality_score=num(a.quality.score),
        quality_level=a.quality.level.value,
        metrics={
            name: LiveMetricOut(median=num(m.median), sd=num(m.sd)) for name, m in a.metrics.items()
        },
        findings=[FindingOut.model_validate(finding_to_dict(f)) for f in a.findings],
    )


class SummaryPublisher:
    """Live summary sink: one ``live.summary`` event per summary (about once a second)."""

    def __init__(self, events: Hub[EventMessage], wall: Callable[[], float] = time.time) -> None:
        self._events = events
        self._wall = wall

    def __call__(self, summary: AnalysisResult) -> None:
        self._events.publish(LiveSummaryEvent(ts=self._wall(), payload=summary_payload(summary)))
