"""Framing assistant (issue #12): is the camera placed for a repeatable measurement?

Checked on every live frame, so the rider can move the camera before recording. The checks
are deliberately simple and explainable; each issue maps to one instruction in the interface.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import numpy as np

from openbikefit.domain.quality import LEG_HEIGHT_GOOD
from openbikefit.domain.skeleton import LEGS, Pose, Side

FRAMING_MIN_CONF = 0.5
EDGE_MARGIN = 0.03  # share of the image size kept free around the rider's points
# Side-on, both hips nearly overlap; their horizontal gap grows as the camera turns towards
# the front or the back. Expressed as a share of the thigh length (indicative heuristic).
MAX_HIP_GAP_OF_THIGH = 0.25


class FramingIssue(StrEnum):
    NO_RIDER = "no_rider"
    JOINTS_HIDDEN = "joints_hidden"  # a joint of the filmed side is not seen
    RIDER_TOO_SMALL = "rider_too_small"  # move the camera closer
    TOO_CLOSE_TO_EDGE = "too_close_to_edge"  # part of the rider near or out of the frame
    CAMERA_NOT_SIDE_ON = "camera_not_side_on"  # turn the camera perpendicular to the bike


@dataclass(frozen=True, slots=True)
class FramingReport:
    issues: tuple[FramingIssue, ...]
    leg_height_ratio: float  # hip-to-ankle length / image height (NaN when not measurable)

    @property
    def ok(self) -> bool:
        return not self.issues


def assess_framing(pose: Pose | None, side: Side | None, width: int, height: int) -> FramingReport:
    if pose is None or side is None:
        return FramingReport((FramingIssue.NO_RIDER,), float("nan"))
    ids = LEGS[side]
    joints = (ids.shoulder, ids.elbow, ids.wrist, ids.hip, ids.knee, ids.ankle, ids.toe)
    points = np.array([pose.point(kp, FRAMING_MIN_CONF) for kp in joints])
    seen = ~np.isnan(points).any(axis=1)
    issues: list[FramingIssue] = []
    if not seen.all():
        issues.append(FramingIssue.JOINTS_HIDDEN)

    visible = points[seen]
    if visible.size:
        mx, my = EDGE_MARGIN * width, EDGE_MARGIN * height
        inside = (
            (visible[:, 0] >= mx)
            & (visible[:, 0] <= width - mx)
            & (visible[:, 1] >= my)
            & (visible[:, 1] <= height - my)
        )
        if not inside.all():
            issues.append(FramingIssue.TOO_CLOSE_TO_EDGE)

    hip = pose.point(ids.hip, FRAMING_MIN_CONF)
    knee = pose.point(ids.knee, FRAMING_MIN_CONF)
    ankle = pose.point(ids.ankle, FRAMING_MIN_CONF)
    leg_ratio = float(np.linalg.norm(ankle - hip)) / height if height > 0 else float("nan")
    if np.isfinite(leg_ratio) and leg_ratio < LEG_HEIGHT_GOOD:
        issues.append(FramingIssue.RIDER_TOO_SMALL)

    other = LEGS["right" if side == "left" else "left"]
    far_hip = pose.point(other.hip, FRAMING_MIN_CONF)
    thigh = float(np.linalg.norm(knee - hip))
    hip_gap = abs(float(far_hip[0] - hip[0]))  # NaN when either hip is not seen
    if np.isfinite(thigh) and thigh > 0 and hip_gap > MAX_HIP_GAP_OF_THIGH * thigh:
        issues.append(FramingIssue.CAMERA_NOT_SIDE_ON)

    return FramingReport(tuple(issues), leg_ratio)
