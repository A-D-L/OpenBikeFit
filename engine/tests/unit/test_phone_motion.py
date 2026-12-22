"""The phone's accelerometer vertical over the sensor channel (issue #46)."""

from __future__ import annotations

import logging
import math

import pytest
from openbikefit.adapters.phone_link.motion import (
    MOTION_GRACE_S,
    MotionTracker,
    SensorReading,
    parse_sensor,
)
from openbikefit.application.ports import MotionState

G = 9.81


def tilted_up(roll_deg: float) -> tuple[float, float]:
    """Up in the image's pixel axes (y down) for an upright camera rolled by ``roll_deg``."""
    a = math.radians(roll_deg)
    return G * math.sin(a), -G * math.cos(a)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ('{"up": [0.5, -9.8]}', SensorReading((0.5, -9.8))),
        (b'{"up": [9.81, 0]}', SensorReading((9.81, 0.0))),
        ('{"up": [0.5, -9.8], "angle": 90}', SensorReading((0.5, -9.8), 90)),
        ('{"up": [0.5, -9.8], "angle": 270.0}', SensorReading((0.5, -9.8), 270)),
        ('{"up": [0.5, -9.8], "angle": "portrait"}', SensorReading((0.5, -9.8))),
        ('{"up": [0.5, -9.8], "angle": true}', SensorReading((0.5, -9.8))),
        ('{"up": [0, 0]}', None),  # free fall or no sensor
        ('{"up": [1e9, 0]}', None),
        ('{"up": [true, 9.8]}', None),
        ('{"up": "down"}', None),
        ('{"up": [1, 2, 3]}', None),
        ('{"motion": "denied"}', None),
        ("not json", None),
        ("[1, 2]", None),
        ('{"up": [0, 9.8], "pad": "' + "x" * 300 + '"}', None),
    ],
)
def test_sensor_messages(message: str | bytes, expected: SensorReading | None) -> None:
    assert parse_sensor(message) == expected


def reading(up: tuple[float, float], angle: int | None = None) -> SensorReading:
    return SensorReading(up, angle)


def test_no_state_before_the_phone_is_connected() -> None:
    tracker = MotionTracker()
    tracker.restart(1)
    assert tracker.state(0.0) is None


def test_pending_then_missing_when_nothing_arrives() -> None:
    tracker = MotionTracker()
    tracker.restart(1)
    tracker.connected(1, now=10.0)
    assert tracker.state(11.0) is MotionState.PENDING
    assert tracker.state(10.0 + MOTION_GRACE_S) is MotionState.MISSING
    assert tracker.up is None
    assert tracker.roll_deg is None


def test_a_reading_before_connected_counts() -> None:
    # In both real sessions of 2026-12-21 the vertical arrived just before "connected".
    tracker = MotionTracker()
    tracker.restart(1)
    up = tilted_up(-8.3)
    assert tracker.receive(1, reading(up))
    tracker.connected(1, now=0.0)
    assert tracker.state(100.0) is MotionState.OK
    assert tracker.up == up
    assert tracker.roll_deg == pytest.approx(-8.3)


def test_the_old_camera_page_reaches_ok() -> None:
    # The page served before this change sends only {"up": [x, y]}, no screen angle.
    tracker = MotionTracker()
    tracker.restart(1)
    tracker.connected(1, now=0.0)
    parsed = parse_sensor('{"up": [9.81, 0]}')
    assert parsed is not None
    tracker.receive(1, parsed)
    for t in (1.0, MOTION_GRACE_S, 60.0):
        assert tracker.state(t) is MotionState.OK


def test_a_reading_of_a_previous_room_is_ignored() -> None:
    tracker = MotionTracker()
    tracker.restart(1)
    tracker.receive(1, reading(tilted_up(3.0)))
    tracker.restart(2)  # the user stopped and paired again
    assert not tracker.receive(1, reading(tilted_up(5.0)))  # late message of the old link
    tracker.connected(2, now=0.0)
    assert tracker.up is None
    assert tracker.state(MOTION_GRACE_S) is MotionState.MISSING


def test_a_late_reading_clears_missing() -> None:
    tracker = MotionTracker()
    tracker.restart(1)
    tracker.connected(1, now=0.0)
    assert tracker.state(MOTION_GRACE_S + 1.0) is MotionState.MISSING
    tracker.receive(1, reading(tilted_up(2.0)))
    assert tracker.state(MOTION_GRACE_S + 2.0) is MotionState.OK


def test_the_missing_warning_is_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    tracker = MotionTracker()
    tracker.restart(1)
    tracker.connected(1, now=0.0)
    with caplog.at_level(logging.INFO, logger="openbikefit.adapters.phone_link.motion"):
        for t in (MOTION_GRACE_S, MOTION_GRACE_S + 2.0, MOTION_GRACE_S + 4.0):
            tracker.state(t)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "nothing received" in warnings[0].getMessage()


def test_a_change_of_quarter_turns_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # Session 2 of 2026-12-21: 0 turns when the QR code was scanned, 1 turn in the recording.
    # Only the first reading was logged, so the log could not tell the phone was turned later.
    tracker = MotionTracker()
    tracker.restart(1)
    with caplog.at_level(logging.INFO, logger="openbikefit.adapters.phone_link.motion"):
        tracker.receive(1, reading(tilted_up(-7.9), 0))
        tracker.receive(1, reading(tilted_up(-7.5), 0))  # same turn: not logged again
        tracker.receive(1, reading((G, 0.0), 0))  # laid on its side, rotation lock on
    lines = [r.getMessage() for r in caplog.records]
    assert len(lines) == 2
    assert lines[0].startswith("phone vertical: 0 quarter turn(s), -7.9° roll")
    assert "screen angle 0" in lines[0]
    assert lines[1].startswith("phone vertical: 1 quarter turn(s)")


def test_an_inverted_vector_keeps_the_roll() -> None:
    # iOS is commonly reported to give accelerationIncludingGravity with the opposite sign: a
    # 180° turn of the vector. The quarter turns are then wrong (the posture overrules them),
    # but the roll, measured from the nearest axis, is the same.
    up = tilted_up(-8.3)
    upright, inverted = MotionTracker(), MotionTracker()
    upright.restart(1)
    inverted.restart(1)
    upright.receive(1, reading(up))
    inverted.receive(1, reading((-up[0], -up[1])))
    assert inverted.roll_deg == pytest.approx(upright.roll_deg)
