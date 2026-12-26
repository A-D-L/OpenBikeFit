"""Where to look for the rider in each frame of a recording, from a few detections (issue #64).

A pose model reads a crop around the rider, and its keypoints move a little with that crop.
Finding the rider on every frame is by far the slowest part of an analysis, for a rider who
stays in place: a few detections spread over the recording give the same accuracy.

- steady rider and camera: one crop for the whole recording, the median box;
- the rider or the camera moves: the boxes are interpolated between closer detections.

Measured by ``openbikefit_bench.speedup`` (bench/results/speedup__*.json).
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

import numpy as np
from numpy.typing import NDArray

Box = NDArray[np.float64]  # x1, y1, x2, y2 in pixels of the upright image

KEYFRAMES = 16  # detections spread over a recording to place a steady crop
MAX_KEYFRAME_GAP_S = 4.0  # a longer recording gets more of them
FOLLOW_EVERY = 6  # frames between detections when something moves
# Box edges against the median box, in box sizes. Pedalling moves the lower edge by about 10 %;
# the crop has 12.5 % of margin on each side.
STEADY_P90 = 0.15
STEADY_MAX = 0.30
MIN_STEADY_BOXES = 3


class CropMethod(StrEnum):
    """How the crops of a keypoint track were chosen; stored with the track."""

    EVERY_FRAME = "every-frame"  # a detection on each frame
    STEADY = "steady"  # one crop for the whole recording
    FOLLOWING = "following"  # interpolated between detections


@dataclass(frozen=True, slots=True)
class CropPlan:
    method: CropMethod
    boxes: NDArray[np.float64]  # one row per frame, NaN where nobody is in view

    def at(self, frame: int) -> Box | None:
        if not 0 <= frame < len(self.boxes):
            return None
        box = self.boxes[frame]
        return None if np.isnan(box).any() else box


Detections = Sequence[tuple[int, Box | None]]  # (frame number, rider), in frame order


def keyframe_step(frames: int, fps: float) -> int:
    """Frames between two detections of the first look at a recording."""
    spread = frames // KEYFRAMES
    longest = int(MAX_KEYFRAME_GAP_S * fps) if fps > 0 else spread
    return max(1, min(spread, max(1, longest)))


def steady_plan(detections: Detections, frames: int) -> CropPlan | None:
    """One crop for every frame; None if the rider moves, leaves, or was hardly seen."""
    found = [box for _, box in detections if box is not None]
    if len(found) < MIN_STEADY_BOXES or len(found) < len(detections):
        return None
    boxes = np.stack(found)
    median = np.median(boxes, axis=0)
    size = np.array([median[2] - median[0], median[3] - median[1]] * 2)
    if (size <= 0).any():
        return None
    drift = np.abs(boxes - median).max(axis=0) / size
    usual = np.percentile(np.abs(boxes - median), 90, axis=0) / size
    if (usual > STEADY_P90).any() or (drift > STEADY_MAX).any():
        return None
    return CropPlan(CropMethod.STEADY, np.repeat(median[None], frames, axis=0))


def following_plan(detections: Detections, frames: int) -> CropPlan:
    """Boxes interpolated between detections; nobody between two frames without a rider."""
    boxes = np.full((frames, 4), np.nan)
    found = [(i, box) for i, box in detections if box is not None]
    if found:
        at = np.array([i for i, _ in found], dtype=np.float64)
        stacked = np.stack([box for _, box in found])
        every = np.arange(frames, dtype=np.float64)
        boxes = np.stack([np.interp(every, at, stacked[:, k]) for k in range(4)], axis=1)
    seen = [(i, box is not None) for i, box in detections]
    for (i, here), (j, there) in itertools.pairwise(seen):
        if not here and not there:
            boxes[i : j + 1] = np.nan
    if seen and not seen[0][1]:
        boxes[: seen[0][0] + 1] = np.nan
    if seen and not seen[-1][1]:
        boxes[seen[-1][0] :] = np.nan
    return CropPlan(CropMethod.FOLLOWING, boxes)
