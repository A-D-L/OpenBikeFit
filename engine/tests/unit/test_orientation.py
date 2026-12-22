"""Turned phone images (rotation lock on): find the quarter turns that put the rider upright."""

from __future__ import annotations

import cv2
import numpy as np
import pytest
from hypothesis import assume, given
from hypothesis import strategies as st
from openbikefit import simulation
from openbikefit.domain.errors import InsufficientDataError
from openbikefit.domain.orientation import (
    MIN_ROLL_DEG,
    align_tolerance_px,
    apply_affine,
    estimate_roll_deg,
    level_matrix,
    playback_matrix,
    quarter_turns,
    rotate_image,
    rotate_points,
    snap_roll,
    turns_and_roll,
    up_direction,
    upright_size,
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


@pytest.mark.parametrize(
    ("up", "turns", "roll"),
    [
        ((0.0, -1.0), 0, 0.0),  # upright, level
        ((1.0, 0.0), 1, 0.0),  # phone sideways: up is the image's right
        ((0.0, 1.0), 2, 0.0),
        ((-1.0, 0.0), 3, 0.0),
        ((np.sin(np.radians(4.0)), -np.cos(np.radians(4.0))), 0, 4.0),  # 4° off level
        ((np.cos(np.radians(3.0)), np.sin(np.radians(3.0))), 1, 3.0),  # sideways and 3° off
    ],
)
def test_turns_and_roll_from_the_phone(up: tuple[float, float], turns: int, roll: float) -> None:
    found = turns_and_roll(up)
    assert found is not None
    assert found[0] == turns
    assert found[1] == pytest.approx(roll, abs=1e-9)


def test_no_vertical_without_a_reading() -> None:
    assert turns_and_roll((0.0, 0.0)) is None
    assert turns_and_roll((float("nan"), 1.0)) is None


def test_levelling_undoes_the_roll() -> None:
    """A level torso at 40° seen by a camera rolled by 5° reads 35° or 45°; levelled, 40°."""
    roll = 5.0
    hip, shoulder = (
        np.array([400.0, 300.0]),
        np.array([400.0 + np.cos(np.radians(40)), 300.0 - np.sin(np.radians(40))]),
    )
    # What the rolled camera sees: the scene turned by -roll (counterclockwise on screen).
    seen = apply_affine(np.stack([hip, shoulder]), level_matrix(W, H, -roll))
    up_in_image = (np.sin(np.radians(roll)), -np.cos(np.radians(roll)))
    _, measured_roll = turns_and_roll(up_in_image) or (0, 0.0)
    level = apply_affine(seen, level_matrix(W, H, measured_roll))
    assert np.allclose(level, np.stack([hip, shoulder]))


@given(st.floats(-30, 30), st.floats(50, W - 50), st.floats(50, H - 50))
def test_points_follow_the_levelled_image(roll: float, x: float, y: float) -> None:
    image = np.zeros((H, W, 3), dtype=np.uint8)
    xi, yi = int(x), int(y)
    image[yi - 1 : yi + 2, xi - 1 : xi + 2] = 255
    m = level_matrix(W, H, roll)
    out = cv2.warpAffine(image, m, (W, H))
    p = apply_affine(np.array([[xi + 0.5, yi + 0.5]]), m)[0]
    assume(2 <= p[0] < W - 2 and 2 <= p[1] < H - 2)  # still inside the turned image
    assert out[int(p[1]), int(p[0]), 0] > 0


# --- playback copy (issue #42) ----------------------------------------------------------------


@pytest.mark.parametrize("turns", [0, 1, 2, 3])
def test_playback_matrix_turns_pixels_like_rotate_image(turns: int) -> None:
    """With no roll and no resize, the copy is exactly what the pipeline analysed."""
    rng = np.random.default_rng(turns)
    image = rng.integers(0, 255, (6, 10, 3), dtype=np.uint8)
    up_w, up_h = upright_size(10, 6, turns)
    m = playback_matrix(10, 6, turns, 0.0, up_w, up_h)
    warped = cv2.warpAffine(image, m, (up_w, up_h), flags=cv2.INTER_NEAREST)
    np.testing.assert_array_equal(warped, rotate_image(image, turns))


@given(
    st.integers(0, 3),
    st.floats(-30.0, 30.0),
    st.floats(0.2, 1.0),
    st.floats(0.0, 1.0),
    st.floats(0.0, 1.0),
)
def test_playback_matrix_moves_keypoints_where_the_copy_shows_them(
    turns: int, roll: float, scale: float, u: float, v: float
) -> None:
    """A keypoint, scaled to the copy, falls on the pixel the copy took from the stored frame."""
    raw_w, raw_h = 720, 1280
    up_w, up_h = upright_size(raw_w, raw_h, turns)
    out_w, out_h = round(up_w * scale / 2) * 2, round(up_h * scale / 2) * 2
    p = np.array([[u * (raw_w - 1), v * (raw_h - 1)]])
    # The keypoint as the pipeline reports it: turned, then levelled (continuous coordinates).
    keypoint = rotate_points(p + 0.5, raw_w, raw_h, turns)
    if abs(roll) >= MIN_ROLL_DEG:
        keypoint = apply_affine(keypoint, level_matrix(up_w, up_h, roll))
    in_copy = keypoint * [out_w / up_w, out_h / up_h]
    # The copy's pixel (index) showing raw pixel p; its centre is at index + 0.5.
    pixel = apply_affine(p, playback_matrix(raw_w, raw_h, turns, roll, out_w, out_h))
    np.testing.assert_allclose(pixel + 0.5, in_copy, atol=1e-6)


@given(st.floats(-20.0, 20.0), st.integers(0, 10_000))
def test_estimate_roll_finds_the_levelling_back(roll: float, seed: int) -> None:
    rng = np.random.default_rng(seed)
    w, h = 1280, 720
    detected = rng.uniform([200, 100], [1080, 620], (40, 2))
    stored = apply_affine(detected, level_matrix(w, h, roll)) + rng.normal(0, 1.0, (40, 2))
    detected[3] = np.nan  # a keypoint the model did not give
    weights = np.ones(40)
    weights[5] = 0.0
    found, rms = estimate_roll_deg(detected, stored, weights, (w / 2, h / 2))
    assert found == pytest.approx(roll, abs=0.3)
    assert rms < 2.5


def test_estimate_roll_of_identical_points_is_zero() -> None:
    pts = np.array([[100.0, 100.0], [300.0, 120.0], [500.0, 400.0]] * 3)
    roll, rms = estimate_roll_deg(pts, pts, np.ones(9), (320.0, 240.0))
    assert roll == pytest.approx(0.0, abs=1e-9)
    assert rms == pytest.approx(0.0, abs=1e-9)


def test_estimate_roll_needs_enough_points() -> None:
    pts = np.array([[100.0, 100.0], [300.0, 120.0], [500.0, 400.0]] * 2)
    with pytest.raises(InsufficientDataError):
        estimate_roll_deg(pts, pts, np.array([1, 1, 1, 1, 1, 0.0]), (320.0, 240.0))


def test_small_rolls_snap_to_none_like_the_pipeline() -> None:
    assert snap_roll(0.2) == 0.0
    assert snap_roll(-0.29) == 0.0
    assert snap_roll(-8.0) == -8.0


def test_align_tolerance_grows_with_the_image() -> None:
    assert align_tolerance_px(1280, 720) > align_tolerance_px(640, 360) > 6.0
