"""Canonical 19-keypoint skeleton (ARCHITECTURE.md §6).

Coordinates are pixels of the source image after lens-distortion correction, origin top-left,
y pointing down. A keypoint the model does not provide is NaN with a confidence of 0.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from openbikefit.domain.errors import InvalidPoseError

Side = Literal["left", "right"]
SIDES: tuple[Side, Side] = ("left", "right")


class Kp(IntEnum):
    """Canonical keypoint ids. The order is part of the storage format: never reorder."""

    NOSE = 0
    L_SHOULDER = 1
    R_SHOULDER = 2
    L_ELBOW = 3
    R_ELBOW = 4
    L_WRIST = 5
    R_WRIST = 6
    L_EAR = 7
    R_EAR = 8
    L_HIP = 9
    R_HIP = 10
    L_KNEE = 11
    R_KNEE = 12
    L_ANKLE = 13
    R_ANKLE = 14
    L_HEEL = 15
    R_HEEL = 16
    L_TOE = 17
    R_TOE = 18


NUM_KEYPOINTS = len(Kp)

SkeletonCapabilities = frozenset[Kp]
ALL_KEYPOINTS: SkeletonCapabilities = frozenset(Kp)


@dataclass(frozen=True, slots=True)
class LegIds:
    """Keypoints of one side of the body, from shoulder to toe."""

    shoulder: Kp
    elbow: Kp
    wrist: Kp
    ear: Kp
    hip: Kp
    knee: Kp
    ankle: Kp
    heel: Kp
    toe: Kp


LEGS: dict[Side, LegIds] = {
    "left": LegIds(
        Kp.L_SHOULDER,
        Kp.L_ELBOW,
        Kp.L_WRIST,
        Kp.L_EAR,
        Kp.L_HIP,
        Kp.L_KNEE,
        Kp.L_ANKLE,
        Kp.L_HEEL,
        Kp.L_TOE,
    ),
    "right": LegIds(
        Kp.R_SHOULDER,
        Kp.R_ELBOW,
        Kp.R_WRIST,
        Kp.R_EAR,
        Kp.R_HIP,
        Kp.R_KNEE,
        Kp.R_ANKLE,
        Kp.R_HEEL,
        Kp.R_TOE,
    ),
}

# Bones drawn by the overlay and used for plausibility checks.
BONES: tuple[tuple[Kp, Kp], ...] = (
    (Kp.L_SHOULDER, Kp.R_SHOULDER),
    (Kp.L_SHOULDER, Kp.L_ELBOW),
    (Kp.L_ELBOW, Kp.L_WRIST),
    (Kp.R_SHOULDER, Kp.R_ELBOW),
    (Kp.R_ELBOW, Kp.R_WRIST),
    (Kp.L_SHOULDER, Kp.L_HIP),
    (Kp.R_SHOULDER, Kp.R_HIP),
    (Kp.L_HIP, Kp.R_HIP),
    (Kp.L_HIP, Kp.L_KNEE),
    (Kp.L_KNEE, Kp.L_ANKLE),
    (Kp.R_HIP, Kp.R_KNEE),
    (Kp.R_KNEE, Kp.R_ANKLE),
    (Kp.L_ANKLE, Kp.L_HEEL),
    (Kp.L_HEEL, Kp.L_TOE),
    (Kp.L_ANKLE, Kp.L_TOE),
    (Kp.R_ANKLE, Kp.R_HEEL),
    (Kp.R_HEEL, Kp.R_TOE),
    (Kp.R_ANKLE, Kp.R_TOE),
    (Kp.NOSE, Kp.L_EAR),
    (Kp.NOSE, Kp.R_EAR),
)


@dataclass(frozen=True, slots=True)
class Pose:
    """One rider in one frame, canonical schema."""

    xy: NDArray[np.float64]  # (19, 2)
    conf: NDArray[np.float64]  # (19,) in [0, 1]

    def __post_init__(self) -> None:
        if self.xy.shape != (NUM_KEYPOINTS, 2):
            raise InvalidPoseError(f"xy must have shape ({NUM_KEYPOINTS}, 2), got {self.xy.shape}")
        if self.conf.shape != (NUM_KEYPOINTS,):
            raise InvalidPoseError(
                f"conf must have shape ({NUM_KEYPOINTS},), got {self.conf.shape}"
            )

    @staticmethod
    def empty() -> Pose:
        return Pose(xy=np.full((NUM_KEYPOINTS, 2), np.nan), conf=np.zeros(NUM_KEYPOINTS))

    def point(self, kp: Kp, min_conf: float = 0.0) -> NDArray[np.float64]:
        """Position of ``kp``, NaN if its confidence is below ``min_conf``."""
        if self.conf[kp] < min_conf or self.conf[kp] == 0.0:
            return np.full(2, np.nan)
        return self.xy[kp].copy()


def to_canonical(
    points: NDArray[np.floating], scores: NDArray[np.floating], mapping: dict[Kp, int]
) -> Pose:
    """Map a model's raw keypoints ``(K, 2)`` and scores ``(K,)`` to the canonical schema."""
    xy = np.full((NUM_KEYPOINTS, 2), np.nan)
    conf = np.zeros(NUM_KEYPOINTS)
    for kp, idx in mapping.items():
        xy[kp] = points[idx]
        conf[kp] = float(np.clip(scores[idx], 0.0, 1.0))
    return Pose(xy=xy, conf=conf)
