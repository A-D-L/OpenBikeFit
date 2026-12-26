"""First look at a recording: which way is up, and where the rider is (issue #64)."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass

from openbikefit.application.pipeline import PipelineStep
from openbikefit.application.ports import (
    Frame,
    FrameSource,
    PoseFrameProcessor,
    ProcessorInfo,
    RiderLocator,
)
from openbikefit.application.prefetch import prefetch
from openbikefit.domain.crop import (
    FOLLOW_EVERY,
    Box,
    CropPlan,
    following_plan,
    keyframe_step,
    steady_plan,
)
from openbikefit.domain.orientation import rotate_image
from openbikefit.domain.skeleton import Pose, SkeletonCapabilities

log = logging.getLogger(__name__)

ORIENTATION_PROBES = 60  # frames read, at most, to learn which way is up
PROBES_PER_BOX = 15  # of them in the same box before the rider is located again
FIRST_LOOK_SHARE = 0.6  # of the planning progress; the rest if the rider has to be followed

Progress = Callable[[float], None]
OpenFrames = Callable[[], tuple[FrameSource, Iterator[Frame]]]


@dataclass(frozen=True, slots=True)
class RecordingPlan:
    turns: int
    crops: CropPlan
    detections: int


class PlannedProcessor:
    """Runs the pose model on the planned crop of each frame: no detection, no tracking."""

    def __init__(self, inner: PoseFrameProcessor, locator: RiderLocator, plan: CropPlan) -> None:
        self._inner = inner
        self._locator = locator
        self._plan = plan

    @property
    def capabilities(self) -> SkeletonCapabilities:
        return self._inner.capabilities

    @property
    def info(self) -> ProcessorInfo:
        return self._inner.info

    def reset(self) -> None:
        return None

    def process(self, frame: Frame) -> Pose | None:
        box = self._plan.at(frame.frame_id)
        return None if box is None else self._locator.pose_in(frame, box)


class ProbingProcessor:
    """Learns the orientation cheaply: the same box for a few frames, found again after a turn."""

    def __init__(self, inner: PoseFrameProcessor, locator: RiderLocator) -> None:
        self._inner = inner
        self._locator = locator
        self._box: Box | None = None
        self._uses = 0
        self.detections = 0

    @property
    def capabilities(self) -> SkeletonCapabilities:
        return self._inner.capabilities

    @property
    def info(self) -> ProcessorInfo:
        return self._inner.info

    def reset(self) -> None:
        self._box = None

    def process(self, frame: Frame) -> Pose | None:
        if self._box is None or self._uses >= PROBES_PER_BOX:
            self._box, self._uses = self._locator.locate(frame.image), 0
            self.detections += 1
        self._uses += 1
        return None if self._box is None else self._locator.pose_in(frame, self._box)


def plan_recording(
    processor: PoseFrameProcessor,
    make_step: Callable[[PoseFrameProcessor], PipelineStep],
    open_frames: OpenFrames,
    progress: Progress,
) -> RecordingPlan | None:
    """Orientation and crops of a recording, or None when they cannot be planned.

    ``make_step`` gives the pipeline step that learns the orientation on the first frames. None
    (every frame then gets its own detection): a one-stage model, a source of unknown length,
    or a rider whose posture never settles which way is up.
    """
    if not isinstance(processor, RiderLocator):
        return None
    look = _Look(processor, ProbingProcessor(processor, processor), make_step)
    source, frames = open_frames()
    total = source.info.frame_count
    try:
        if not total:
            return None
        every = keyframe_step(total, source.info.fps)
        count = 0
        with closing(prefetch(frames)) as ahead:
            for i, frame in enumerate(ahead):
                progress(FIRST_LOOK_SHARE * min(1.0, i / total))
                if not look.at(i, frame, every):
                    log.info("orientation still unsure after %d frames", ORIENTATION_PROBES)
                    return None
                count = i + 1
    finally:
        source.close()
    if not look.oriented or not look.seen:
        return None
    crops = steady_plan(look.seen, count)
    if crops is None:
        crops = following_plan(_follow(look, open_frames, total, progress), count)
    return RecordingPlan(look.turns, crops, look.detections)


class _Look:
    def __init__(
        self,
        locator: RiderLocator,
        prober: ProbingProcessor,
        make_step: Callable[[PoseFrameProcessor], PipelineStep],
    ) -> None:
        self._locator = locator
        self._prober = prober
        self._step = make_step(prober)
        self._probing = True  # the last probe saw the rider: look at the next frame too
        self.probes = 0
        self._located = 0
        self.seen: list[tuple[int, Box | None]] = []

    @property
    def turns(self) -> int:
        return self._step.turns

    @property
    def detections(self) -> int:
        return self._located + self._prober.detections

    @property
    def oriented(self) -> bool:
        return self._step.oriented

    def at(self, i: int, frame: Frame, every: int) -> bool:
        """False once the orientation has taken too many frames."""
        due = i % every == 0
        if not self.oriented and (self._probing or due):
            self.probes += 1
            self._probing = self._step.process(frame, 0.0).detected
            if not self.oriented:
                return self.probes < ORIENTATION_PROBES
            due = True  # the first frame known to be upright
        if due and self.oriented:
            self.seen.append((i, self.locate(frame)))
        return True

    def locate(self, frame: Frame) -> Box | None:
        self._located += 1
        turns = self.turns
        image = frame.image if turns == 0 else rotate_image(frame.image, turns)
        return self._locator.locate(image)


def _follow(
    look: _Look, open_frames: OpenFrames, total: int, progress: Progress
) -> list[tuple[int, Box | None]]:
    """Closer detections, for a rider or a camera that moves."""
    source, frames = open_frames()
    seen: list[tuple[int, Box | None]] = []
    last: tuple[int, Frame] | None = None
    try:
        with closing(prefetch(frames)) as ahead:
            for i, frame in enumerate(ahead):
                progress(FIRST_LOOK_SHARE + (1 - FIRST_LOOK_SHARE) * min(1.0, i / total))
                last = (i, frame)
                if i % FOLLOW_EVERY == 0:
                    seen.append((i, look.locate(frame)))
        if last is not None and last[0] % FOLLOW_EVERY:
            seen.append((last[0], look.locate(last[1])))
    finally:
        source.close()
    return seen
