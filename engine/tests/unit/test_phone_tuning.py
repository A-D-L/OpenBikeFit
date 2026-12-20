"""Phone link tuning: bitrate floor in the answer, received frame rate (user test 2026-12-20)."""

from __future__ import annotations

import pytest
from openbikefit.adapters.phone_link.tuning import (
    MIN_KBPS,
    START_KBPS,
    RateMeter,
    parse_sensor,
    with_bitrate_floor,
)

ANSWER = "\r\n".join(
    [
        "v=0",
        "m=audio 9 UDP/TLS/RTP/SAVPF 0",
        "a=rtpmap:0 PCMU/8000",
        "m=video 9 UDP/TLS/RTP/SAVPF 97 98 99",
        "a=rtpmap:97 VP8/90000",
        "a=rtpmap:98 rtx/90000",
        "a=fmtp:98 apt=97",
        "a=rtpmap:99 H264/90000",
        "a=fmtp:99 packetization-mode=1;profile-level-id=42e01f",
        "",
    ]
)
FLOOR = f"x-google-start-bitrate={START_KBPS};x-google-min-bitrate={MIN_KBPS}"


def test_video_codecs_get_a_bitrate_floor() -> None:
    sdp = with_bitrate_floor(ANSWER)
    lines = sdp.split("\r\n")
    assert f"a=fmtp:97 {FLOOR}" in lines  # VP8 had no fmtp line
    assert f"a=fmtp:99 packetization-mode=1;profile-level-id=42e01f;{FLOOR}" in lines
    assert "a=fmtp:98 apt=97" in lines  # retransmission is not a codec
    assert lines.index(f"a=fmtp:97 {FLOOR}") == lines.index("a=rtpmap:97 VP8/90000") + 1


def test_audio_and_unknown_lines_are_untouched() -> None:
    sdp = with_bitrate_floor(ANSWER)
    assert "a=rtpmap:0 PCMU/8000\r\nm=video" in sdp
    assert sdp.endswith("\r\n")


def test_idempotent() -> None:
    once = with_bitrate_floor(ANSWER)
    assert with_bitrate_floor(once) == once


def test_rate_meter() -> None:
    meter = RateMeter(window_s=2.0)
    assert meter.fps is None
    for i in range(61):  # 30 frames/s for 2 s
        meter.push(i / 30.0)
    assert meter.fps == pytest.approx(30.0)
    for i in range(1, 9):  # then 4 frames/s
        meter.push(2.0 + i / 4.0)
    assert meter.fps == pytest.approx(4.0, abs=0.6)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ('{"up": [0.5, -9.8]}', (0.5, -9.8)),
        (b'{"up": [9.81, 0]}', (9.81, 0.0)),
        ('{"up": [0, 0]}', None),  # free fall or no sensor
        ('{"up": [1e9, 0]}', None),
        ('{"up": [true, 9.8]}', None),
        ('{"up": "down"}', None),
        ('{"up": [1, 2, 3]}', None),
        ("not json", None),
        ("[1, 2]", None),
        ('{"up": [0, 9.8], "pad": "' + "x" * 300 + '"}', None),
    ],
)
def test_sensor_messages(message: str | bytes, expected: tuple[float, float] | None) -> None:
    assert parse_sensor(message) == expected
