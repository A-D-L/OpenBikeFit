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

from openbikefit.domain.errors import InsufficientDataError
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


# --- the playback copy (issue #42) ------------------------------------------------------------
# The interface replays a copy of the video made upright and levelled like the keypoints, so
# that the points, scaled to the copy's size, fall on the image.

MIN_ROLL_DEG = 0.3  # smaller tilts are left alone (the pipeline does not level them either)
MIN_ALIGN_POINTS = 6
ALIGN_MAX_RMS_FRACTION = 0.015  # of the image diagonal: a correct match leaves model noise only


def upright_size(width: int, height: int, turns: int) -> tuple[int, int]:
    """Size of a ``width``×``height`` image after ``turns`` quarter turns."""
    return (height, width) if turns % 2 else (width, height)


def _quarter_turn_matrix(width: int, height: int, turns: int) -> NDArray[np.float64]:
    """3×3 map of pixel indices that :func:`rotate_image` applies (numpy's ``rot90``)."""
    m = np.eye(3)
    w, h = width, height
    for _ in range(turns % TURNS):
        # One counterclockwise turn: x' = y, y' = (w − 1) − x on pixel indices.
        step = np.array([[0.0, 1.0, 0.0], [-1.0, 0.0, w - 1.0], [0.0, 0.0, 1.0]])
        m = step @ m
        w, h = h, w
    return m


def playback_matrix(
    raw_width: int,
    raw_height: int,
    turns: int,
    roll_deg: float,
    out_width: int,
    out_height: int,
) -> NDArray[np.float64]:
    """2×3 affine map from the stored frame to the playback copy (OpenCV ``warpAffine``).

    Quarter turns as :func:`rotate_image`, then the same levelling as the points
    (:func:`level_matrix` when ``|roll_deg| >= MIN_ROLL_DEG``), then a resize of the upright
    image to ``out_width``×``out_height``. A keypoint (x, y) then lands at
    (x · out_width / upright_width, y · out_height / upright_height) in the copy.
    """
    up_w, up_h = upright_size(raw_width, raw_height, turns)
    m = _quarter_turn_matrix(raw_width, raw_height, turns)
    # Points are continuous coordinates, pixel i covering [i, i + 1): its centre is i + 0.5.
    to_points = np.array([[1.0, 0.0, 0.5], [0.0, 1.0, 0.5], [0.0, 0.0, 1.0]])
    m = to_points @ m
    if abs(roll_deg) >= MIN_ROLL_DEG:
        m = np.vstack([level_matrix(up_w, up_h, roll_deg), [0.0, 0.0, 1.0]]) @ m
    resize = np.diag([out_width / up_w, out_height / up_h, 1.0])
    to_pixels = np.array([[1.0, 0.0, -0.5], [0.0, 1.0, -0.5], [0.0, 0.0, 1.0]])
    return (to_pixels @ resize @ m)[:2]


def estimate_roll_deg(
    detected: NDArray[np.float64],
    stored: NDArray[np.float64],
    weights: NDArray[np.float64],
    centre: tuple[float, float],
) -> tuple[float, float]:
    """Roll that turns ``detected`` points onto ``stored`` ones about ``centre``, and the RMS
    distance left (pixels).

    For captures analysed before the roll was stored: the same frames are detected again
    without levelling and compared with the stored, levelled track. Same sign as
    :func:`level_matrix`. Points with a non-finite coordinate or a weight ≤ 0 are ignored.
    """
    a = np.asarray(detected, dtype=np.float64).reshape(-1, 2) - centre
    b = np.asarray(stored, dtype=np.float64).reshape(-1, 2) - centre
    w = np.asarray(weights, dtype=np.float64).reshape(-1)
    ok = np.isfinite(a).all(axis=1) & np.isfinite(b).all(axis=1) & np.isfinite(w) & (w > 0)
    if int(ok.sum()) < MIN_ALIGN_POINTS:
        raise InsufficientDataError("too few keypoints to align the video with its track")
    a, b, w = a[ok], b[ok], w[ok]
    cross = float(np.sum(w * (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])))
    dot = float(np.sum(w * (a[:, 0] * b[:, 0] + a[:, 1] * b[:, 1])))
    roll = math.degrees(math.atan2(cross, dot))
    moved = apply_affine(a, level_matrix(0, 0, roll))  # about the origin: a is centred
    rms = float(np.sqrt(np.sum(w * np.sum((moved - b) ** 2, axis=1)) / np.sum(w)))
    return roll, rms


def snap_roll(roll_deg: float) -> float:
    """Tilts the pipeline leaves alone count as none."""
    return roll_deg if abs(roll_deg) >= MIN_ROLL_DEG else 0.0


def align_tolerance_px(width: int, height: int) -> float:
    """Largest RMS distance between a video's detections and its track that still matches."""
    return ALIGN_MAX_RMS_FRACTION * math.hypot(width, height)
