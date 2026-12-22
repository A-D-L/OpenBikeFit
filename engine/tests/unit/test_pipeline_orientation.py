"""The shared step puts a turned rider upright (phone held sideways with rotation lock on)."""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Iterator
from dataclasses import replace

import numpy as np
import pytest
from openbikefit import simulation
from openbikefit.application.pipeline import PipelineStep
from openbikefit.application.ports import Frame, ProcessorInfo, SourceInfo
from openbikefit.application.runner import ThreadedPipelineRunner
from openbikefit.application.use_cases.analyze_video import log_orientation
from openbikefit.domain.orientation import (
    apply_affine,
    level_matrix,
    rotate_image,
    rotate_points,
)
from openbikefit.domain.skeleton import ALL_KEYPOINTS, Pose, SkeletonCapabilities

W, H = 1600, 1200  # upright image, where the simulated rider lives
FPS = 30.0
GEOMETRY = simulation.RiderGeometry()


def upright_image() -> np.ndarray:
    image = np.zeros((H, W, 3), dtype=np.uint8)
    image[0, 0] = 255  # marks the upright top-left corner
    return image


def turns_of(image: np.ndarray) -> int:
    """How the image was turned from upright, read from the marker."""
    for turns in range(4):
        if image.shape[:2] != ((H, W) if turns % 2 == 0 else (W, H)):
            continue
        x, y = rotate_points(np.array([[0.5, 0.5]]), W, H, turns)[0]
        if image[int(y), int(x), 0] == 255:
            return turns
    raise AssertionError("marker not found")


class TurnAwareProcessor:
    """Finds the simulated rider wherever the image was turned, as a pose model would."""

    def __init__(self) -> None:
        self.calls = 0

    @property
    def capabilities(self) -> SkeletonCapabilities:
        return ALL_KEYPOINTS

    @property
    def info(self) -> ProcessorInfo:
        return ProcessorInfo("turn-aware", "0" * 64, "none", "fp64")

    def reset(self) -> None:
        return None

    def process(self, frame: Frame) -> Pose | None:
        self.calls += 1
        pose = simulation.pose_at(frame.ts_source, GEOMETRY, simulation.Motion())
        turns = turns_of(frame.image)
        return Pose(xy=rotate_points(pose.xy, W, H, turns), conf=pose.conf)


def camera_frames(camera_turns: int, n: int) -> list[Frame]:
    image = rotate_image(upright_image(), camera_turns)
    return [Frame(image, i / FPS, i / FPS, "test", i) for i in range(n)]


@pytest.mark.parametrize("camera", [0, 1, 2, 3])
def test_a_turned_camera_is_measured_upright(camera: int) -> None:
    step = PipelineStep(TurnAwareProcessor(), live_filter=False)
    results = [step.process(f, f.ts_arrival) for f in camera_frames(camera, 12)]
    for r in results:
        assert r.turns == (4 - camera) % 4
        assert (r.width, r.height) == (W, H)
        assert r.angles["back_angle"] == pytest.approx(GEOMETRY.back_angle_deg, abs=0.5)


def test_upright_cameras_cost_one_pose_per_frame() -> None:
    processor = TurnAwareProcessor()
    step = PipelineStep(processor, live_filter=False)
    for f in camera_frames(0, 10):
        step.process(f, f.ts_arrival)
    assert processor.calls == 10


def test_turned_cameras_cost_one_extra_pose_until_locked() -> None:
    processor = TurnAwareProcessor()
    step = PipelineStep(processor, live_filter=False)
    for f in camera_frames(1, 20):
        step.process(f, f.ts_arrival)
    assert processor.calls == 21  # the first frame is measured twice, then the turn is kept


def test_reset_forgets_the_orientation() -> None:
    step = PipelineStep(TurnAwareProcessor(), live_filter=False)
    for f in camera_frames(1, 10):
        step.process(f, f.ts_arrival)
    step.reset()
    first = camera_frames(0, 1)[0]
    assert step.process(first, 0.0).turns == 0


def sensed(frames: list[Frame], up: tuple[float, float]) -> list[Frame]:
    return [replace(f, up=up) for f in frames]


def test_the_phone_vertical_needs_no_extra_pose() -> None:
    processor = TurnAwareProcessor()
    step = PipelineStep(processor, live_filter=False)
    # Camera turned once counterclockwise: the upright scene's top lies on the image's left.
    for f in sensed(camera_frames(1, 10), up=(-1.0, 0.0)):
        r = step.process(f, f.ts_arrival)
        assert r.turns == 3
    assert processor.calls == 10


class RolledCamera(TurnAwareProcessor):
    """The upright rider seen through a camera rolled by ``roll`` degrees."""

    def __init__(self, roll: float) -> None:
        super().__init__()
        self.roll = roll

    def process(self, frame: Frame) -> Pose | None:
        self.calls += 1
        pose = simulation.pose_at(frame.ts_source, GEOMETRY, simulation.Motion())
        return Pose(xy=apply_affine(pose.xy, level_matrix(W, H, -self.roll)), conf=pose.conf)


def test_a_tilted_phone_is_levelled() -> None:
    roll = 6.0
    up = (math.sin(math.radians(roll)), -math.cos(math.radians(roll)))
    frames = camera_frames(0, 8)
    unlevelled = PipelineStep(RolledCamera(roll), live_filter=False)
    tilted = unlevelled.process(frames[0], 0.0).angles["back_angle"]
    assert abs(tilted - GEOMETRY.back_angle_deg) == pytest.approx(roll, abs=0.5)
    step = PipelineStep(RolledCamera(roll), live_filter=False)
    for f in sensed(frames, up):
        r = step.process(f, f.ts_arrival)
        assert r.roll_deg == pytest.approx(roll)
        assert r.angles["back_angle"] == pytest.approx(GEOMETRY.back_angle_deg, abs=0.5)


def test_the_posture_can_overrule_the_phone_and_the_roll_is_kept() -> None:
    # Issue #46, session 2 of 2026-12-21: the phone reported 0 quarter turns, the recording was
    # turned once. Here the phone's vector is a quarter turn off the frames (a phone turned after
    # its reading, or axes that do not match): the rider's posture wins after a few frames.
    roll = 4.0
    up = (math.sin(math.radians(roll)), -math.cos(math.radians(roll)))  # says "upright"
    step = PipelineStep(TurnAwareProcessor(), live_filter=False)
    results = [step.process(f, f.ts_arrival) for f in sensed(camera_frames(1, 12), up)]
    assert step.sensor_turns == 0
    assert results[-1].turns == 3  # what the rider's posture says
    assert step.sensor_overruled == (0, 3)
    # The roll is measured from the nearest axis: a quarter-turn error of the vector (or the
    # 180° of an inverted sign) leaves it unchanged, so it is still applied.
    assert results[-1].roll_deg == pytest.approx(roll)


def test_an_agreeing_phone_is_not_overruled() -> None:
    step = PipelineStep(TurnAwareProcessor(), live_filter=False)
    for f in sensed(camera_frames(1, 10), up=(-1.0, 0.0)):
        step.process(f, f.ts_arrival)
    assert step.sensor_turns == 3
    assert step.sensor_overruled is None


def test_no_sensor_no_overrule() -> None:
    step = PipelineStep(TurnAwareProcessor(), live_filter=False)
    for f in camera_frames(1, 10):
        step.process(f, f.ts_arrival)
    assert step.sensor_turns is None
    assert step.sensor_overruled is None
    step.reset()
    assert step.sensor_turns is None


class LockstepSource:
    """Gives the next frame once the previous one was processed: nothing is dropped."""

    def __init__(self, frames: list[Frame]) -> None:
        self._frames = frames
        self.done = threading.Semaphore(0)

    @property
    def info(self) -> SourceInfo:
        return SourceInfo(W, H, FPS, len(self._frames), "test")

    def frames(self) -> Iterator[Frame]:
        for f in self._frames:
            yield f
            self.done.acquire(timeout=5.0)

    def close(self) -> None:
        return None


def test_live_mode_logs_an_overruled_phone_once(caplog: pytest.LogCaptureFixture) -> None:
    source = LockstepSource(sensed(camera_frames(1, 12), up=(0.0, -9.81)))
    runner = ThreadedPipelineRunner(
        source,
        PipelineStep(TurnAwareProcessor(), live_filter=False),
        lambda _f, _r: source.done.release(),
    )
    with caplog.at_level(logging.WARNING, logger="openbikefit.application.runner"):
        runner.start()
        deadline = time.monotonic() + 10.0
        while runner.running and time.monotonic() < deadline:
            time.sleep(0.02)
        runner.stop()
    assert runner.stats.processed == 12
    lines = [r.getMessage() for r in caplog.records]
    assert lines == ["phone vertical overruled by posture: sensor 0, kept 3"]


def test_the_analysis_says_where_the_vertical_came_from(caplog: pytest.LogCaptureFixture) -> None:
    step = PipelineStep(TurnAwareProcessor(), live_filter=False)
    for f in sensed(camera_frames(1, 12), up=(0.0, -9.81)):
        step.process(f, f.ts_arrival)
    with caplog.at_level(logging.INFO, logger="openbikefit.application.use_cases.analyze_video"):
        log_orientation(step)
    lines = [r.getMessage() for r in caplog.records]
    assert lines == [
        "phone vertical overruled by posture: sensor 0, kept 3",
        "camera vertical from the phone: 0 quarter turn(s), 0.0° roll; video turned 3",
    ]
