"""Angles and distances on 2D points. Pure, vectorised: inputs are ``(..., 2)`` arrays."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]


def joint_angle(a: FloatArray, b: FloatArray, c: FloatArray) -> FloatArray:
    """Interior angle ABC in degrees: 180 when A, B and C are aligned. NaN if a point is NaN."""
    ba = np.asarray(a, dtype=np.float64) - b
    bc = np.asarray(c, dtype=np.float64) - b
    norms = np.linalg.norm(ba, axis=-1) * np.linalg.norm(bc, axis=-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        cos = np.sum(ba * bc, axis=-1) / norms
    result = np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))
    return np.where(norms > 0, result, np.nan)


def flexion(a: FloatArray, b: FloatArray, c: FloatArray) -> FloatArray:
    """Flexion in degrees as fitters use it: 0 for a straight joint (180 - interior angle)."""
    return 180.0 - joint_angle(a, b, c)


def incline_to_horizontal(lower: FloatArray, upper: FloatArray) -> FloatArray:
    """Angle in degrees of the segment lower → upper above the horizontal (image y points down).

    Independent of the riding direction: a torso leaning 40° is 40° whether the rider faces left
    or right.
    """
    d = np.asarray(upper, dtype=np.float64) - lower
    return np.degrees(np.arctan2(-d[..., 1], np.abs(d[..., 0])))


def distance(a: FloatArray, b: FloatArray) -> FloatArray:
    return np.linalg.norm(np.asarray(a, dtype=np.float64) - b, axis=-1)


def third_side(a: float, b: float, angle_deg: float) -> float:
    """Law of cosines: length opposite ``angle_deg`` in a triangle with sides ``a`` and ``b``."""
    gamma = np.radians(angle_deg)
    return float(np.sqrt(a * a + b * b - 2.0 * a * b * np.cos(gamma)))
