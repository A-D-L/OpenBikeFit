"""Turned phone images (rotation lock on): find the quarter turns that put the rider upright."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from openbikefit import simulation
from openbikefit.domain.orientation import (
    quarter_turns,
    rotate_image,
    rotate_points,
    up_direction,
)
from openbikefit.domain.skeleton import LEGS, Pose

W, H = 640, 480


def turned(pose: Pose, turns: int) -> Pose:
    return Pose(xy=rotate_points(pose.xy, W, H, turns), conf=pose.conf)


@pytest.mark.parametrize("t", [0.0, 0.25, 0.5, 0.75])
@pytest.mark.parametrize("camera", [0, 1, 2, 3])
def test_turns_put_the_rider_back_upright(t: float, camera: int) -> None:
    pose = simulation.pose_at(t, simulation.RiderGeometry(), simulation.Motion())
    assert quarter_turns(pose) == 0
    seen = turned(pose, camera)  # what a turned phone delivers
    assert quarter_turns(seen) == (4 - camera) % 4


def test_the_user_test_case() -> None:
    """Ankle → shoulder of (+617, +146) px: the rider's head points to the image's right."""
    pose = simulation.pose_at(0.0, simulation.RiderGeometry(), simulation.Motion())
    xy = np.full_like(pose.xy, np.nan)
    conf = np.zeros_like(pose.conf)
    ids = LEGS["left"]
    xy[ids.ankle], xy[ids.shoulder] = (245.0, 802.0), (862.0, 948.0)
    conf[[ids.ankle, ids.shoulder]] = 0.7
    assert quarter_turns(Pose(xy=xy, conf=conf)) == 1


def test_unknown_without_shoulder_and_ankle() -> None:
    pose = simulation.pose_at(0.0, simulation.RiderGeometry(), simulation.Motion())
    assert up_direction(Pose(xy=pose.xy, conf=np.zeros_like(pose.conf))) is None
    assert quarter_turns(Pose(xy=pose.xy, conf=np.zeros_like(pose.conf))) is None


@given(st.integers(0, 3), st.floats(0, W), st.floats(0, H))
def test_points_follow_the_image(turns: int, x: float, y: float) -> None:
    image = np.zeros((H, W, 3), dtype=np.uint8)
    xi, yi = min(int(x), W - 1), min(int(y), H - 1)
    image[yi, xi] = 255
    out = rotate_image(image, turns)
    p = rotate_points(np.array([[xi + 0.5, yi + 0.5]]), W, H, turns)[0]
    assert out[int(p[1]), int(p[0]), 0] == 255


def test_no_copy_without_a_turn() -> None:
    image = np.zeros((H, W, 3), dtype=np.uint8)
    assert rotate_image(image, 0) is image
    assert rotate_image(image, 1).shape == (W, H, 3)
