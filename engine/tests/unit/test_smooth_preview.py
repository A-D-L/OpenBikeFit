"""Smooth live preview: every frame shown, a little late, with an interpolated skeleton."""

from __future__ import annotations

import numpy as np
import pytest
from openbikefit import simulation
from openbikefit.application.pipeline import FrameResult
from openbikefit.application.ports import Frame
from openbikefit.application.smooth_preview import (
    MAX_DELAY_S,
    MIN_DELAY_S,
    PreviewTimeline,
    interpolate,
)
from openbikefit.domain.skeleton import Pose

FPS = 30.0
IMAGE = np.zeros((4, 4, 3), dtype=np.uint8)


def frame(i: int) -> Frame:
    return Frame(IMAGE, i / FPS, i / FPS, "test", i)


def result(i: int, latency: float, x: float | None = None) -> FrameResult:
    pose = simulation.pose_at(i / FPS, simulation.RiderGeometry(), simulation.Motion())
    if x is not None:
        pose = Pose(xy=np.full_like(pose.xy, x), conf=pose.conf)
    return FrameResult(
        frame_id=i,
        ts_source=i / FPS,
        ts_arrival=i / FPS,
        width=4,
        height=4,
        pose=pose,
        side="left",
        angles={},
        latency_s=latency,
    )


def test_every_frame_is_shown_in_order_with_a_skeleton() -> None:
    timeline = PreviewTimeline()
    shown: list[int] = []
    for i in range(60):
        timeline.add_frame(frame(i))
        if i % 6 == 0:  # the model keeps up with one frame in six (5 per second)
            timeline.add_result(result(i, latency=0.2))
        shown += [f.frame_id for f, r in timeline.due(i / FPS) if r.pose is not None]
    shown += [f.frame_id for f, _ in timeline.due(10.0)]
    assert shown == sorted(shown)
    assert len(shown) >= 55  # only the first frames, before any result, may be missing


def test_the_skeleton_is_interpolated_between_analysed_frames() -> None:
    timeline = PreviewTimeline()
    for i in range(7):
        timeline.add_frame(frame(i))
    timeline.add_result(result(0, 0.1, x=0.0))
    timeline.add_result(result(6, 0.1, x=60.0))
    due = timeline.due(10.0)
    xs = [float(r.pose.xy[0, 0]) for _, r in due if r.pose is not None]
    assert xs == pytest.approx([0.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0])
    assert [r.frame_id for _, r in due] == list(range(7))


def test_the_delay_follows_the_model_latency() -> None:
    timeline = PreviewTimeline()
    assert timeline.delay_s == MIN_DELAY_S
    timeline.add_result(result(0, latency=0.4))
    assert timeline.delay_s == pytest.approx(0.5)
    timeline.add_result(result(1, latency=5.0))
    assert timeline.delay_s == MAX_DELAY_S


def test_frames_wait_for_the_delay() -> None:
    timeline = PreviewTimeline()
    timeline.add_frame(frame(0))
    timeline.add_result(result(0, latency=0.3))
    assert timeline.due(0.1) == []
    assert len(timeline.due(0.5)) == 1


def test_a_missing_point_keeps_the_known_one() -> None:
    a = simulation.pose_at(0.0, simulation.RiderGeometry(), simulation.Motion())
    xy = a.xy.copy()
    xy[0] = np.nan
    b = Pose(xy=xy, conf=a.conf)
    mid = interpolate(a, b, 0.5)
    assert np.allclose(mid.xy[0], a.xy[0])
