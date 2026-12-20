"""Canonical 19-keypoint schema (ARCHITECTURE.md §6) and per-model mappings."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

import numpy as np
from numpy.typing import NDArray


class Kp(IntEnum):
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

# Index in the model's own output for each canonical keypoint; None = not provided.
_COCO17: dict[Kp, int] = {
    Kp.NOSE: 0,
    Kp.L_EAR: 3,
    Kp.R_EAR: 4,
    Kp.L_SHOULDER: 5,
    Kp.R_SHOULDER: 6,
    Kp.L_ELBOW: 7,
    Kp.R_ELBOW: 8,
    Kp.L_WRIST: 9,
    Kp.R_WRIST: 10,
    Kp.L_HIP: 11,
    Kp.R_HIP: 12,
    Kp.L_KNEE: 13,
    Kp.R_KNEE: 14,
    Kp.L_ANKLE: 15,
    Kp.R_ANKLE: 16,
}

MAPPINGS: dict[str, dict[Kp, int]] = {
    "coco17": _COCO17,
    # Halpe-26: COCO-17 + head, neck, hip, big toes (20, 21), small toes, heels (24, 25).
    "halpe26": {**_COCO17, Kp.L_TOE: 20, Kp.R_TOE: 21, Kp.L_HEEL: 24, Kp.R_HEEL: 25},
    # COCO-WholeBody-133: body 0-16, then feet 17-22.
    "wholebody133": {**_COCO17, Kp.L_TOE: 17, Kp.L_HEEL: 19, Kp.R_TOE: 20, Kp.R_HEEL: 22},
    "blazepose33": {
        Kp.NOSE: 0,
        Kp.L_EAR: 7,
        Kp.R_EAR: 8,
        Kp.L_SHOULDER: 11,
        Kp.R_SHOULDER: 12,
        Kp.L_ELBOW: 13,
        Kp.R_ELBOW: 14,
        Kp.L_WRIST: 15,
        Kp.R_WRIST: 16,
        Kp.L_HIP: 23,
        Kp.R_HIP: 24,
        Kp.L_KNEE: 25,
        Kp.R_KNEE: 26,
        Kp.L_ANKLE: 27,
        Kp.R_ANKLE: 28,
        Kp.L_HEEL: 29,
        Kp.R_HEEL: 30,
        Kp.L_TOE: 31,
        Kp.R_TOE: 32,
    },
}


@dataclass(frozen=True, slots=True)
class Pose:
    """One person in one frame, canonical schema, source-image pixels."""

    xy: NDArray[np.float64]  # (19, 2), NaN when not provided
    conf: NDArray[np.float64]  # (19,), 0 when not provided


def to_canonical(points: NDArray[np.floating], scores: NDArray[np.floating], schema: str) -> Pose:
    """Map a model's raw keypoints (K, 2) and scores (K,) to the canonical schema."""
    mapping = MAPPINGS[schema]
    xy = np.full((NUM_KEYPOINTS, 2), np.nan)
    conf = np.zeros(NUM_KEYPOINTS)
    for kp, idx in mapping.items():
        xy[kp] = points[idx]
        conf[kp] = float(np.clip(scores[idx], 0.0, 1.0))
    return Pose(xy=xy, conf=conf)


def empty_pose() -> Pose:
    return Pose(xy=np.full((NUM_KEYPOINTS, 2), np.nan), conf=np.zeros(NUM_KEYPOINTS))


def capabilities(schema: str) -> frozenset[Kp]:
    return frozenset(MAPPINGS[schema])
