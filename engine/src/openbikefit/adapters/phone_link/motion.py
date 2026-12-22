"""The phone's accelerometer vertical, received over the ``sensors`` data channel (§12, #46).

The camera page sends ``{"up": [x, y], "angle": a}`` every 0.5 s: up (opposite gravity) in the
sent image's pixel axes (y down), and the screen angle it used to turn the device's axes into
the image's (older pages send no angle). Nothing is sent when the phone refuses or lacks motion
sensors; the page shows the reason itself, and the engine reports the vertical as missing.

:class:`MotionTracker` keeps the state of one phone link. It has no lock: the pairing adapter
calls it under its own.
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass

from openbikefit.application.ports import MotionState
from openbikefit.domain.orientation import turns_and_roll

log = logging.getLogger(__name__)

SENSOR_CHANNEL = "sensors"
MAX_SENSOR_MESSAGE = 256
MIN_GRAVITY = 1.0  # m/s²: below this the phone is falling or the reading is broken
MAX_GRAVITY = 30.0
# After "connected", how long to wait for a first reading before calling it missing. The page
# sends every 0.5 s (SEND_PERIOD_MS in apps/phone-camera/src/sensors.ts) as soon as the channel
# is open, which in practice is just before the connection is reported.
MOTION_GRACE_S = 5.0
SCREEN_ANGLES = (0, 90, 180, 270)


@dataclass(frozen=True, slots=True)
class SensorReading:
    up: tuple[float, float]  # opposite gravity, in the sent image's pixel axes (y down)
    screen_angle: int | None = None  # screen.orientation.angle on the phone; None: old page


def _numbers(value: object) -> tuple[float, float] | None:
    if not isinstance(value, list) or len(value) != 2:  # pyright: ignore[reportUnknownArgumentType]
        return None
    x, y = value  # pyright: ignore[reportUnknownVariableType]
    if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in (x, y)):  # pyright: ignore[reportUnknownVariableType]
        return None
    return float(x), float(y)  # pyright: ignore[reportUnknownArgumentType]


def _angle(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    angle = round(value) if math.isfinite(value) else None
    return angle if angle in SCREEN_ANGLES else None


def parse_sensor(message: str | bytes) -> SensorReading | None:
    """A reading of the camera page, or None for anything malformed."""
    if len(message) > MAX_SENSOR_MESSAGE:
        return None
    try:
        data: object = json.loads(message)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    fields: dict[str, object] = data  # pyright: ignore[reportUnknownVariableType]
    up = _numbers(fields.get("up"))
    if up is None:
        return None
    norm = math.hypot(*up)
    if not (math.isfinite(norm) and MIN_GRAVITY <= norm <= MAX_GRAVITY):
        return None
    return SensorReading(up, _angle(fields.get("angle")))


class MotionTracker:
    """Whether the phone's vertical arrives, for one link at a time."""

    def __init__(self, grace_s: float = MOTION_GRACE_S) -> None:
        self._grace = grace_s
        self._generation = 0
        self._connected_at: float | None = None
        self._up: tuple[float, float] | None = None
        self._roll: float | None = None
        self._turns: int | None = None
        self._warned = False

    def restart(self, generation: int) -> None:
        """Forget the previous link; only readings of ``generation`` count from now on."""
        self._generation = generation
        self._connected_at = None
        self._up, self._roll, self._turns = None, None, None
        self._warned = False

    def receive(self, generation: int, reading: SensorReading) -> bool:
        """Keep ``reading``; False when it belongs to a previous link or gives no direction."""
        if generation != self._generation:
            return False
        sensed = turns_and_roll(reading.up)
        if sensed is None:
            return False
        turns, roll = sensed
        if turns != self._turns:  # the first reading, or the phone was turned since
            log.info(
                "phone vertical: %d quarter turn(s), %.1f° roll (screen angle %s)",
                turns,
                roll,
                "unknown" if reading.screen_angle is None else reading.screen_angle,
            )
        self._up, self._roll, self._turns = reading.up, roll, turns
        return True

    def connected(self, generation: int, now: float) -> None:
        if generation == self._generation:
            self._connected_at = now

    def state(self, now: float) -> MotionState | None:
        """None before the phone is connected."""
        if self._connected_at is None:
            return None
        if self._up is not None:
            return MotionState.OK
        if now - self._connected_at < self._grace:
            return MotionState.PENDING
        if not self._warned:
            self._warned = True
            log.warning(
                "phone vertical: nothing received %.0f s after connecting "
                "(motion refused or unavailable on the phone, or an old camera page)",
                now - self._connected_at,
            )
        return MotionState.MISSING

    @property
    def up(self) -> tuple[float, float] | None:
        """The latest reading, carried by the frames."""
        return self._up

    @property
    def roll_deg(self) -> float | None:
        return self._roll
