"""Crops planned from a few detections (issue #64)."""

from __future__ import annotations

import numpy as np
import pytest
from openbikefit.domain.crop import (
    KEYFRAMES,
    Box,
    CropMethod,
    following_plan,
    keyframe_step,
    steady_plan,
)

RIDER = np.array([200.0, 100.0, 500.0, 700.0])


def pedalling(n: int, drift: float = 0.0) -> list[tuple[int, Box | None]]:
    """The lower edge follows the pedals (±8 % of the height); ``drift`` in pixels per box."""
    return [
        (10 * i, RIDER + np.array([drift * i, 0, drift * i, 48 * np.sin(1.9 * i)]))
        for i in range(n)
    ]


def test_a_rider_in_place_gets_one_crop() -> None:
    seen = pedalling(16)
    plan = steady_plan(seen, 160)
    assert plan is not None
    assert plan.method is CropMethod.STEADY
    first = plan.at(0)
    assert first is not None
    np.testing.assert_allclose(first, RIDER, atol=30)
    for i in (1, 80, 159):
        np.testing.assert_array_equal(plan.at(i), first)
    assert plan.at(160) is None


def test_one_odd_detection_does_not_move_the_crop() -> None:
    seen = pedalling(16)
    seen[5] = (50, RIDER + np.array([-60, 0, 0, 0]))
    plan, clean = steady_plan(seen, 160), steady_plan(pedalling(16), 160)
    assert plan is not None
    assert clean is not None
    np.testing.assert_allclose(plan.boxes[0], clean.boxes[0], atol=5)


def test_no_steady_crop_for_a_rider_who_moves_leaves_or_is_hardly_seen() -> None:
    assert steady_plan(pedalling(16, drift=12.0), 160) is None  # rides across the picture
    bumped = [
        (i, b + 120 if n > 12 and b is not None else b) for n, (i, b) in enumerate(pedalling(16))
    ]
    assert steady_plan(bumped, 160) is None  # the phone moved near the end
    assert steady_plan([*pedalling(15), (150, None)], 160) is None
    assert steady_plan(pedalling(2), 20) is None


def test_following_interpolates_between_detections() -> None:
    plan = following_plan([(0, RIDER), (10, RIDER + 100)], 12)
    assert plan.method is CropMethod.FOLLOWING
    np.testing.assert_allclose(plan.boxes[5], RIDER + 50)
    np.testing.assert_allclose(plan.boxes[11], RIDER + 100)


def test_following_finds_nobody_where_nobody_was_seen() -> None:
    plan = following_plan(
        [(0, None), (6, None), (12, RIDER), (18, RIDER), (24, None), (30, None)], 36
    )
    assert [plan.at(i) is None for i in (0, 6, 12, 15, 18, 26, 35)] == [
        True, True, False, False, False, True, True,
    ]  # fmt: skip
    assert following_plan([(0, None)], 3).at(1) is None


@pytest.mark.parametrize(
    ("frames", "fps", "step"),
    [
        (900, 30.0, 56),
        (900, 0.0, 56),
        (5, 30.0, 1),
        (18000, 30.0, 120),  # ten minutes: still a look every 4 s
    ],
)
def test_keyframes_are_spread_over_the_recording(frames: int, fps: float, step: int) -> None:
    assert keyframe_step(frames, fps) == step
    assert len(range(0, frames, step)) >= min(frames, KEYFRAMES)
