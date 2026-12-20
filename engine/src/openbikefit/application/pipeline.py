"""The single pure step ``process(frame) -> FrameResult`` (ARCHITECTURE.md §7).

Shared by the live mode, the recording mode and the benchmark, so that numbers agree everywhere.
"Pure" means: no I/O and no knowledge of where frames come from or where results go. The pose
processor keeps its own tracking state, and the live filters keep theirs.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace

import numpy as np

from openbikefit.application.ports import Frame, PoseFrameProcessor
from openbikefit.domain.camera import Intrinsics, undistort_points
from openbikefit.domain.framing import FramingReport, assess_framing
from openbikefit.domain.geometry import flexion, incline_to_horizontal, joint_angle
from openbikefit.domain.kinematics import CONF_THRESHOLD, OneEuroFilter
from openbikefit.domain.orientation import quarter_turns, rotate_image
from openbikefit.domain.skeleton import LEGS, Kp, Pose, Side

LIVE_ANGLES = ("knee_flexion", "hip_angle", "back_angle", "elbow_flexion", "ankle_angle")
VOTES_TO_LOCK = 5  # frames that agree on the orientation before it is kept for good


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
    turns: int = 0  # counterclockwise quarter turns applied to the frame; width/height are after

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
    # Put a turned rider upright (phone held sideways, rotation lock on). Off with intrinsics:
    # undistortion works in the camera's own pixel grid.
    auto_orient: bool = True
    _filters: dict[str, OneEuroFilter] = field(default_factory=lambda: {}, init=False)
    _votes: Counter[int] = field(default_factory=Counter[int], init=False)
    _turns: int = field(default=0, init=False)
    _locked: bool = field(default=False, init=False)

    def reset(self) -> None:
        self.processor.reset()
        for f in self._filters.values():
            f.reset()
        self._votes.clear()
        self._turns, self._locked = 0, False

    def _orient(self, frame: Frame) -> tuple[Frame, Pose | None]:
        """The frame turned upright and its pose; learns the turn from the first frames."""
        turned = self._turned(frame, self._turns)
        pose = self.processor.process(turned)
        if self._locked or pose is None or not self.auto_orient or self.intrinsics is not None:
            return turned, pose
        relative = quarter_turns(pose)
        if relative is None:
            return turned, pose
        seen = (self._turns + relative) % 4
        self._votes[seen] += 1
        best, votes = self._votes.most_common(1)[0]
        self._locked = votes >= VOTES_TO_LOCK
        if best != self._turns:
            self._turns = best
            self.processor.reset()  # its tracking state belongs to the other orientation
            turned = self._turned(frame, best)
            pose = self.processor.process(turned)
        return turned, pose

    @property
    def turns(self) -> int:
        """Counterclockwise quarter turns currently applied to the frames."""
        return self._turns

    @staticmethod
    def _turned(frame: Frame, turns: int) -> Frame:
        return frame if turns == 0 else replace(frame, image=rotate_image(frame.image, turns))

    def process(self, frame: Frame, now: float) -> FrameResult:
        """Run the processor on ``frame``. ``now`` is a monotonic clock reading, in seconds."""
        frame, pose = self._orient(frame)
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
            turns=self._turns,
        )
