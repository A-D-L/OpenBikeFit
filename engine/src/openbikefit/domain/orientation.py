"""Which way is up: images from a phone held sideways (rotation lock on) arrive turned by 90°.

A rider on a bike always has the shoulders above the ankles. The direction ankle → shoulder in
the image tells how many quarter turns put the rider upright. Pose models trained on upright
people still find a turned rider well enough for that, but not well enough to measure angles.

A phone also knows the true vertical from its accelerometer. That gives the quarter turns and,
beyond them, the camera's roll: a phone a few degrees off level tilts every angle measured
against the horizontal (the back angle) by as much, which the rider's posture cannot reveal.
"""

from __future__ import annotations

import math

import numpy as np
from numpy.typing import NDArray

from openbikefit.domain.skeleton import LEGS, Pose

MIN_CONF = 0.3
MIN_LENGTH_PX = 20.0  # shorter than that, the direction is noise
QUARTER_DEG = 90.0
MIN_UP_NORM = 1e-6
TURNS = 4


def up_direction(pose: Pose, min_conf: float = MIN_CONF) -> NDArray[np.float64] | None:
    """Mean vector ankle → shoulder over both sides (image coordinates, y down), or None."""
    vectors: list[NDArray[np.float64]] = []
    for ids in LEGS.values():
        shoulder, ankle = pose.point(ids.shoulder, min_conf), pose.point(ids.ankle, min_conf)
        v = np.asarray(shoulder, dtype=np.float64) - ankle
        if np.all(np.isfinite(v)):
            vectors.append(v)
    if not vectors:
        return None
    mean = np.mean(vectors, axis=0)
    return mean if float(np.hypot(*mean)) >= MIN_LENGTH_PX else None


def quarter_turns(pose: Pose) -> int | None:
    """Counterclockwise quarter turns of the image that put the rider upright (0-3), or None.

    One counterclockwise turn moves the image's right side to the top.
    """
    up = up_direction(pose)
    if up is None:
        return None
    angle = math.degrees(math.atan2(-up[1], up[0]))  # 90° = straight up on screen
    return _turns_of_angle(angle)


def _turns_of_angle(angle_deg: float) -> int:
    return round((QUARTER_DEG - angle_deg) / QUARTER_DEG) % TURNS


def turns_and_roll(up: tuple[float, float]) -> tuple[int, float] | None:
    """Quarter turns and remaining roll (degrees, -45 to 45) from the camera's measured up.

    ``up`` is the direction opposite gravity in the image's pixel axes (y down). After the
    quarter turns, a positive roll means up points to the right of the image's vertical: the
    camera leans to the left, and level points are found by turning them back by ``roll``.
    """
    x, y = up
    if not (math.isfinite(x) and math.isfinite(y)) or math.hypot(x, y) < MIN_UP_NORM:
        return None
    angle = math.degrees(math.atan2(-y, x))  # 90° = straight up on screen
    turns = _turns_of_angle(angle)
    roll = QUARTER_DEG - (angle + turns * QUARTER_DEG)
    roll = (roll + 180.0) % 360.0 - 180.0
    return turns, roll


def level_matrix(width: int, height: int, roll_deg: float) -> NDArray[np.float64]:
    """2×3 affine map that turns an image (and its points) by ``roll_deg`` about its centre.

    Positive turns clockwise on screen, which levels a camera whose roll is positive. Same
    convention as OpenCV's ``warpAffine``.
    """
    a = math.radians(roll_deg)
    c, s = math.cos(a), math.sin(a)
    cx, cy = width / 2.0, height / 2.0
    # Clockwise on screen with y down: x' = c·x − s·y, y' = s·x + c·y about the centre.
    return np.array([[c, -s, cx - c * cx + s * cy], [s, c, cy - s * cx - c * cy]], dtype=np.float64)


def apply_affine(xy: NDArray[np.float64], matrix: NDArray[np.float64]) -> NDArray[np.float64]:
    pts = np.asarray(xy, dtype=np.float64)
    return pts @ matrix[:, :2].T + matrix[:, 2]


def rotate_image(image: NDArray[np.uint8], turns: int) -> NDArray[np.uint8]:
    """``image`` turned counterclockwise ``turns`` times (a contiguous copy when turned)."""
    turns %= TURNS
    if turns == 0:
        return image
    return np.ascontiguousarray(np.rot90(image, turns))


def rotate_points(
    xy: NDArray[np.float64], width: int, height: int, turns: int
) -> NDArray[np.float64]:
    """Points of a ``width``×``height`` image, moved with :func:`rotate_image`."""
    out = np.asarray(xy, dtype=np.float64).copy()
    w, h = width, height
    for _ in range(turns % TURNS):
        x, y = out[..., 0].copy(), out[..., 1].copy()
        out[..., 0], out[..., 1] = y, w - x
        w, h = h, w
    return out
