"""Phone link tuning: keep the frame rate up on the local network.

In a real test (2026-12-20) the phone sent 1080p at 3-4 frames per second: the browser starts
around 300 kbit/s and only raises its bitrate as fast as the receiver's estimate grows, which
aiortc derives from what it already receives. On a local network, a floor in the answer lets
the phone start at a useful bitrate. Browsers built on libwebrtc read these parameters; others
ignore them.
"""

from __future__ import annotations

import json
import math
import re
from collections import deque

START_KBPS = 2500
MIN_KBPS = 1000
VIDEO_CODECS = ("VP8", "VP9", "H264", "AV1")
_RTPMAP = re.compile(r"^a=rtpmap:(\d+) ([A-Za-z0-9-]+)/")
_FLOOR_KEY = "x-google-min-bitrate"


def with_bitrate_floor(sdp: str) -> str:
    """``sdp`` with a start and minimum bitrate on each video codec."""
    floor = f"x-google-start-bitrate={START_KBPS};{_FLOOR_KEY}={MIN_KBPS}"
    lines = sdp.split("\r\n")
    codecs = {
        m.group(1)
        for line in lines
        if (m := _RTPMAP.match(line)) and m.group(2).upper() in VIDEO_CODECS
    }
    with_fmtp = {
        line.split()[0].removeprefix("a=fmtp:") for line in lines if line.startswith("a=fmtp:")
    }
    out: list[str] = []
    for line in lines:
        kept = line
        if line.startswith("a=fmtp:"):
            pt = line.split()[0].removeprefix("a=fmtp:")
            if pt in codecs and _FLOOR_KEY not in line:
                kept = f"{line};{floor}"
        out.append(kept)
        m = _RTPMAP.match(line)
        if m and m.group(1) in codecs and m.group(1) not in with_fmtp:
            out.append(f"a=fmtp:{m.group(1)} {floor}")
    return "\r\n".join(out)


SENSOR_CHANNEL = "sensors"
MAX_SENSOR_MESSAGE = 256
MIN_GRAVITY = 1.0  # m/s²: below this the phone is falling or the reading is broken
MAX_GRAVITY = 30.0


def _numbers(value: object) -> tuple[float, float] | None:
    if not isinstance(value, list) or len(value) != 2:  # pyright: ignore[reportUnknownArgumentType]
        return None
    x, y = value  # pyright: ignore[reportUnknownVariableType]
    if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in (x, y)):  # pyright: ignore[reportUnknownVariableType]
        return None
    return float(x), float(y)  # pyright: ignore[reportUnknownArgumentType]


def parse_sensor(message: str | bytes) -> tuple[float, float] | None:
    """``{"up": [x, y]}`` from the camera page: up in the sent image's pixel axes (y down)."""
    if len(message) > MAX_SENSOR_MESSAGE:
        return None
    try:
        data: object = json.loads(message)
    except ValueError:
        return None
    up = _numbers(data.get("up")) if isinstance(data, dict) else None  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
    if up is None:
        return None
    norm = math.hypot(*up)
    return up if math.isfinite(norm) and MIN_GRAVITY <= norm <= MAX_GRAVITY else None


class RateMeter:
    """Frames per second over the last ``window_s`` seconds of timestamps."""

    def __init__(self, window_s: float = 2.0) -> None:
        self._window = window_s
        self._ts: deque[float] = deque()

    def push(self, ts: float) -> None:
        self._ts.append(ts)
        while self._ts and self._ts[0] < ts - self._window:
            self._ts.popleft()

    @property
    def fps(self) -> float | None:
        if len(self._ts) < 2:
            return None
        span = self._ts[-1] - self._ts[0]
        return (len(self._ts) - 1) / span if span > 0 else None
