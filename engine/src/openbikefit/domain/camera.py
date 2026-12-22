"""Camera model: intrinsics, lens distortion and pixel → millimetre scale (ARCHITECTURE.md §8).

Distortion is corrected on keypoints, not on images: it is far cheaper and keeps the original
video untouched. The model is OpenCV's Brown-Conrady (k1, k2, p1, p2, k3).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from openbikefit.domain.errors import CalibrationError

FloatArray = NDArray[np.float64]

UNDISTORT_ITERATIONS = 10


@dataclass(frozen=True, slots=True)
class Distortion:
    k1: float = 0.0
    k2: float = 0.0
    p1: float = 0.0
    p2: float = 0.0
    k3: float = 0.0

    @property
    def is_identity(self) -> bool:
        return not any((self.k1, self.k2, self.p1, self.p2, self.k3))


@dataclass(frozen=True, slots=True)
class Intrinsics:
    fx: float
    fy: float
    cx: float
    cy: float
    distortion: Distortion = field(default_factory=Distortion)

    @staticmethod
    def from_fov(width: int, height: int, horizontal_fov_deg: float) -> Intrinsics:
        """Pinhole intrinsics for a camera whose only known property is its horizontal FOV."""
        if not 0.0 < horizontal_fov_deg < 180.0:
            raise CalibrationError(f"horizontal FOV must be in (0, 180), got {horizontal_fov_deg}")
        f = (width / 2.0) / np.tan(np.radians(horizontal_fov_deg) / 2.0)
        return Intrinsics(fx=float(f), fy=float(f), cx=width / 2.0, cy=height / 2.0)


def distort_normalized(xy: FloatArray, d: Distortion) -> FloatArray:
    """Apply the distortion model to normalised image coordinates ``(..., 2)``."""
    x, y = xy[..., 0], xy[..., 1]
    r2 = x * x + y * y
    radial = 1.0 + d.k1 * r2 + d.k2 * r2 * r2 + d.k3 * r2 * r2 * r2
    xd = x * radial + 2.0 * d.p1 * x * y + d.p2 * (r2 + 2.0 * x * x)
    yd = y * radial + d.p1 * (r2 + 2.0 * y * y) + 2.0 * d.p2 * x * y
    return np.stack([xd, yd], axis=-1)


def undistort_points(points: FloatArray, k: Intrinsics) -> FloatArray:
    """Remove lens distortion from pixel coordinates ``(..., 2)``; NaN stays NaN.

    Fixed-point iteration, as in OpenCV's ``undistortPoints``; ten iterations are well below a
    hundredth of a pixel for the moderate distortion of phones and webcams.
    """
    pts = np.asarray(points, dtype=np.float64)
    if k.distortion.is_identity:
        return pts.copy()
    norm = np.stack([(pts[..., 0] - k.cx) / k.fx, (pts[..., 1] - k.cy) / k.fy], axis=-1)
    und = norm.copy()
    for _ in range(UNDISTORT_ITERATIONS):
        und = und - (distort_normalized(und, k.distortion) - norm)
    return np.stack([und[..., 0] * k.fx + k.cx, und[..., 1] * k.fy + k.cy], axis=-1)


def distort_points(points: FloatArray, k: Intrinsics) -> FloatArray:
    """Inverse of :func:`undistort_points` (used by tests and the overlay)."""
    pts = np.asarray(points, dtype=np.float64)
    norm = np.stack([(pts[..., 0] - k.cx) / k.fx, (pts[..., 1] - k.cy) / k.fy], axis=-1)
    d = distort_normalized(norm, k.distortion)
    return np.stack([d[..., 0] * k.fx + k.cx, d[..., 1] * k.fy + k.cy], axis=-1)


@dataclass(frozen=True, slots=True)
class Scale:
    """Millimetres per pixel in the plane of the bike."""

    mm_per_px: float

    def __post_init__(self) -> None:
        if not np.isfinite(self.mm_per_px) or self.mm_per_px <= 0:
            raise CalibrationError(f"mm_per_px must be positive, got {self.mm_per_px}")

    def to_mm(self, px: float) -> float:
        return px * self.mm_per_px

    def to_px(self, mm: float) -> float:
        return mm / self.mm_per_px


def scale_from_reference(
    end_a: FloatArray,
    end_b: FloatArray,
    length_mm: float,
    object_distance_mm: float | None = None,
    bike_plane_distance_mm: float | None = None,
) -> Scale:
    """Scale from an object of known length seen in the (undistorted) image.

    If the object is not in the plane of the bike, give both distances from the camera: the
    scale is corrected by similar triangles (a farther plane has more millimetres per pixel).
    """
    length_px = float(np.linalg.norm(np.asarray(end_b, dtype=np.float64) - end_a))
    if not np.isfinite(length_px) or length_px < 1.0:
        raise CalibrationError("the reference object is less than one pixel long")
    if length_mm <= 0:
        raise CalibrationError(f"reference length must be positive, got {length_mm}")
    mm_per_px = length_mm / length_px
    if (object_distance_mm is None) != (bike_plane_distance_mm is None):
        raise CalibrationError("give both distances, or neither")
    if object_distance_mm is not None and bike_plane_distance_mm is not None:
        if object_distance_mm <= 0 or bike_plane_distance_mm <= 0:
            raise CalibrationError("distances must be positive")
        mm_per_px *= bike_plane_distance_mm / object_distance_mm
    return Scale(mm_per_px=mm_per_px)


@dataclass(frozen=True, slots=True)
class CameraSetup:
    """How a capture was filmed. Stored with every capture."""

    device: str
    width: int
    height: int
    fps: float
    intrinsics: Intrinsics | None = None
    scale: Scale | None = None
    distance_mm: float | None = None
    height_mm: float | None = None
    # How the stored video's frames were put upright (issue #42): counterclockwise quarter
    # turns, then the camera roll (degrees) the points were levelled by. None: not recorded
    # (captures analysed before it was stored).
    turns: int | None = None
    roll_deg: float | None = None
