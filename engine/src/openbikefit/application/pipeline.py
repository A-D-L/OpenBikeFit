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
from openbikefit.domain.orientation import (
    MIN_ROLL_DEG,
    apply_affine,
    level_matrix,
    quarter_turns,
    rotate_image,
    turns_and_roll,
)
from openbikefit.domain.skeleton import LEGS, Kp, Pose, Side

LIVE_ANGLES = ("knee_flexion", "hip_angle", "back_angle", "elbow_flexion", "ankle_angle")
VOTES_TO_LOCK = 5  # frames that agree on the orientation before it is kept for good
SENSOR_VOTES = 3  # the phone's accelerometer counts for this many frames: the rider can overrule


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
    roll_deg: float = 0.0  # camera tilt removed from the points (phone accelerometer)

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
    # Quarter turns already learnt on this recording: applied from the first frame, for good.
    known_turns: int | None = None
    _filters: dict[str, OneEuroFilter] = field(default_factory=lambda: {}, init=False)
    _votes: Counter[int] = field(default_factory=Counter[int], init=False)
    _turns: int = field(default=0, init=False)
    _locked: bool = field(default=False, init=False)
    _sensed: bool = field(default=False, init=False)
    _roll: float = field(default=0.0, init=False)
    _sensor_turns: int | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        self._forget_turns()

    def _forget_turns(self) -> None:
        self._turns, self._locked = self.known_turns or 0, self.known_turns is not None

    def reset(self) -> None:
        self.processor.reset()
        for f in self._filters.values():
            f.reset()
        self._votes.clear()
        self._forget_turns()
        self._sensed, self._roll = False, 0.0
        self._sensor_turns = None

    @property
    def oriented(self) -> bool:
        """The orientation will not change any more."""
        return self._locked or not self._orienting

    @property
    def _orienting(self) -> bool:
        return self.auto_orient and self.intrinsics is None

    def _sense(self, frame: Frame) -> None:
        """Take the true vertical from the camera's accelerometer, when the frame has it."""
        if frame.up is None or not self._orienting:
            return
        sensed = turns_and_roll(frame.up)
        if sensed is None:
            return
        # The posture may overrule the phone's quarter turns (see sensor_overruled); the roll is
        # kept even then: it is measured from the nearest axis, so a vector a quarter turn off
        # the frames (or inverted, 180°) gives the same roll.
        turns, self._roll = sensed
        self._sensor_turns = turns
        if not self._sensed and not self._locked:
            self._sensed = True
            self._votes[turns] += SENSOR_VOTES
            if turns != self._turns:
                self._turns = turns
                self.processor.reset()

    def _level(self, pose: Pose | None, frame: Frame) -> Pose | None:
        if pose is None or abs(self._roll) < MIN_ROLL_DEG:
            return pose
        m = level_matrix(frame.width, frame.height, self._roll)
        return Pose(xy=apply_affine(pose.xy, m), conf=pose.conf)

    def _orient(self, frame: Frame) -> tuple[Frame, Pose | None]:
        """The frame turned upright and its pose; learns the turn from the first frames."""
        self._sense(frame)
        turned = self._turned(frame, self._turns)
        pose = self.processor.process(turned)
        if self._locked or pose is None or not self._orienting:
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

    @property
    def sensor_turns(self) -> int | None:
        """Quarter turns the phone's vertical asks for (latest frame), None without one."""
        return self._sensor_turns

    @property
    def roll_deg(self) -> float:
        """Camera roll currently removed from the points (0 without the phone's vertical)."""
        return self._roll if abs(self._roll) >= MIN_ROLL_DEG else 0.0

    @property
    def sensor_overruled(self) -> tuple[int, int] | None:
        """(phone's turns, kept turns) once the rider's posture has locked another turn."""
        sensor = self._sensor_turns
        if not self._locked or sensor is None or sensor == self._turns:
            return None
        return sensor, self._turns

    @staticmethod
    def _turned(frame: Frame, turns: int) -> Frame:
        return frame if turns == 0 else replace(frame, image=rotate_image(frame.image, turns))

    def process(self, frame: Frame, now: float) -> FrameResult:
        """Run the processor on ``frame``. ``now`` is a monotonic clock reading, in seconds."""
        frame, pose = self._orient(frame)
        pose = self._level(pose, frame)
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
            roll_deg=self.roll_deg,
        )
