"""Which way is up: images from a phone held sideways (rotation lock on) arrive turned by 90°.

A rider on a bike always has the shoulders above the ankles. The direction ankle → shoulder in
the image tells how many quarter turns put the rider upright. Pose models trained on upright
people still find a turned rider well enough for that, but not well enough to measure angles.
"""

from __future__ import annotations

import math

import numpy as np
from numpy.typing import NDArray

from openbikefit.domain.skeleton import LEGS, Pose

MIN_CONF = 0.3
MIN_LENGTH_PX = 20.0  # shorter than that, the direction is noise
QUARTER_DEG = 90.0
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
    return round((QUARTER_DEG - angle) / QUARTER_DEG) % TURNS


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
