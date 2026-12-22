from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from openbikefit.domain.geometry import (
    distance,
    flexion,
    incline_to_horizontal,
    joint_angle,
    third_side,
)

coord = st.floats(min_value=-5000, max_value=5000, allow_nan=False, allow_infinity=False)
point = st.tuples(coord, coord).map(lambda p: np.array(p, dtype=np.float64))


def test_right_angle() -> None:
    a, b, c = np.array([0.0, 1.0]), np.array([0.0, 0.0]), np.array([1.0, 0.0])
    assert joint_angle(a, b, c) == pytest.approx(90.0)
    assert flexion(a, b, c) == pytest.approx(90.0)


def test_straight_and_folded() -> None:
    b = np.array([0.0, 0.0])
    assert joint_angle(np.array([-1.0, 0.0]), b, np.array([2.0, 0.0])) == pytest.approx(180.0)
    assert joint_angle(np.array([1.0, 0.0]), b, np.array([2.0, 0.0])) == pytest.approx(0.0)


def test_nan_and_degenerate_points_give_nan() -> None:
    b = np.array([0.0, 0.0])
    assert np.isnan(joint_angle(np.array([np.nan, 0.0]), b, np.array([1.0, 0.0])))
    assert np.isnan(joint_angle(b, b, np.array([1.0, 0.0])))


def test_vectorised() -> None:
    a = np.array([[0.0, 1.0], [-1.0, 0.0]])
    b = np.zeros((2, 2))
    c = np.array([[1.0, 0.0], [1.0, 0.0]])
    np.testing.assert_allclose(joint_angle(a, b, c), [90.0, 180.0])


@given(point, point, point)
def test_angle_is_bounded_and_symmetric(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> None:
    angle = float(joint_angle(a, b, c))
    if math.isnan(angle):
        return
    assert 0.0 <= angle <= 180.0
    assert angle == pytest.approx(float(joint_angle(c, b, a)), abs=1e-6)


@given(point, point, point, st.floats(-math.pi, math.pi), coord, coord)
def test_angle_is_invariant_to_rotation_and_translation(
    a: np.ndarray, b: np.ndarray, c: np.ndarray, theta: float, dx: float, dy: float
) -> None:
    if min(np.linalg.norm(a - b), np.linalg.norm(c - b)) < 1e-3:
        return
    rot = np.array([[math.cos(theta), -math.sin(theta)], [math.sin(theta), math.cos(theta)]])
    shift = np.array([dx, dy])
    moved = [rot @ p + shift for p in (a, b, c)]
    assert float(joint_angle(*moved)) == pytest.approx(float(joint_angle(a, b, c)), abs=1e-4)


def test_incline_ignores_riding_direction() -> None:
    hip = np.array([0.0, 0.0])
    assert incline_to_horizontal(hip, np.array([10.0, -10.0])) == pytest.approx(45.0)
    assert incline_to_horizontal(hip, np.array([-10.0, -10.0])) == pytest.approx(45.0)


def test_distance_and_law_of_cosines() -> None:
    assert distance(np.array([0.0, 0.0]), np.array([3.0, 4.0])) == pytest.approx(5.0)
    assert third_side(3.0, 4.0, 90.0) == pytest.approx(5.0)
    assert third_side(1.0, 1.0, 180.0) == pytest.approx(2.0)
