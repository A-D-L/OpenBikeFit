"""The single pure step ``process(frame) -> FrameResult`` (ARCHITECTURE.md §7).

Shared by the live mode, the recording mode and the benchmark, so that numbers agree everywhere.
"Pure" means: no I/O and no knowledge of where frames come from or where results go. The pose
processor keeps its own tracking state, and the live filters keep theirs.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from openbikefit.application.ports import Frame, PoseFrameProcessor
from openbikefit.domain.camera import Intrinsics, undistort_points
from openbikefit.domain.framing import FramingReport, assess_framing
from openbikefit.domain.geometry import flexion, incline_to_horizontal, joint_angle
from openbikefit.domain.kinematics import CONF_THRESHOLD, OneEuroFilter
from openbikefit.domain.skeleton import LEGS, Kp, Pose, Side

LIVE_ANGLES = ("knee_flexion", "hip_angle", "back_angle", "elbow_flexion", "ankle_angle")


@dataclass(frozen=True, slots=True)
class FrameResult:
    frame_id: int
    ts_source: float
    ts_arrival: float
    width: int
    height: int
    pose: Pose | None
    side: Side | None
    angles: dict[str, float]  # live, filtered; NaN when not measurable
    latency_s: float  # from frame arrival to result, for diagnostics
    framing: FramingReport | None = None  # framing assistant (#12), set by the pipeline step

    @property
    def detected(self) -> bool:
        return self.pose is not None


def _side_of(pose: Pose) -> Side:
    def score(side: Side) -> float:
        ids = LEGS[side]
        return float(pose.conf[[ids.hip, ids.knee, ids.ankle]].mean())

    return "left" if score("left") >= score("right") else "right"


def instant_angles(pose: Pose, side: Side, min_conf: float = CONF_THRESHOLD) -> dict[str, float]:
    ids = LEGS[side]

    def p(kp: Kp) -> np.ndarray:
        return pose.point(kp, min_conf)

    return {
        "knee_flexion": float(flexion(p(ids.hip), p(ids.knee), p(ids.ankle))),
        "hip_angle": float(joint_angle(p(ids.shoulder), p(ids.hip), p(ids.knee))),
        "back_angle": float(incline_to_horizontal(p(ids.hip), p(ids.shoulder))),
        "elbow_flexion": float(flexion(p(ids.shoulder), p(ids.elbow), p(ids.wrist))),
        "ankle_angle": float(joint_angle(p(ids.knee), p(ids.ankle), p(ids.toe))),
    }


@dataclass
class PipelineStep:
    processor: PoseFrameProcessor
    intrinsics: Intrinsics | None = None
    side: Side | None = None  # None = choose the side facing the camera, frame by frame
    live_filter: bool = True
    _filters: dict[str, OneEuroFilter] = field(default_factory=lambda: {}, init=False)

    def reset(self) -> None:
        self.processor.reset()
        for f in self._filters.values():
            f.reset()

    def process(self, frame: Frame, now: float) -> FrameResult:
        """Run the processor on ``frame``. ``now`` is a monotonic clock reading, in seconds."""
        pose = self.processor.process(frame)
        if pose is not None and self.intrinsics is not None:
            pose = Pose(xy=undistort_points(pose.xy, self.intrinsics), conf=pose.conf)
        side: Side | None = None
        angles: dict[str, float] = dict.fromkeys(LIVE_ANGLES, float("nan"))
        if pose is not None:
            side = self.side or _side_of(pose)
            angles = instant_angles(pose, side)
            if self.live_filter:
                angles = {
                    k: self._filters.setdefault(k, OneEuroFilter())(frame.ts_source, v)
                    for k, v in angles.items()
                }
        return FrameResult(
            frame_id=frame.frame_id,
            ts_source=frame.ts_source,
            ts_arrival=frame.ts_arrival,
            width=frame.width,
            height=frame.height,
            pose=pose,
            side=side,
            angles=angles,
            latency_s=max(0.0, now - frame.ts_arrival),
            framing=assess_framing(pose, side, frame.width, frame.height),
        )
