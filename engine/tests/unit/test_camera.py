from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from openbikefit.domain.camera import (
    Distortion,
    Intrinsics,
    Scale,
    distort_points,
    scale_from_reference,
    undistort_points,
)
from openbikefit.domain.errors import CalibrationError

PHONE = Intrinsics(
    fx=1500.0,
    fy=1500.0,
    cx=960.0,
    cy=540.0,
    distortion=Distortion(k1=-0.12, k2=0.05, p1=0.001, p2=-0.0005, k3=0.0),
)


@given(st.floats(0, 1920), st.floats(0, 1080))
def test_undistort_inverts_distort(x: float, y: float) -> None:
    p = np.array([x, y])
    back = undistort_points(distort_points(p, PHONE), PHONE)
    np.testing.assert_allclose(back, p, atol=0.01)


def test_identity_distortion_is_a_copy() -> None:
    k = Intrinsics(fx=1000, fy=1000, cx=500, cy=500)
    pts = np.array([[1.0, 2.0], [np.nan, np.nan]])
    out = undistort_points(pts, k)
    np.testing.assert_array_equal(out, pts)
    assert out is not pts


def test_from_fov() -> None:
    k = Intrinsics.from_fov(1920, 1080, 90.0)
    assert k.fx == pytest.approx(960.0)
    assert (k.cx, k.cy) == (960.0, 540.0)
    with pytest.raises(CalibrationError):
        Intrinsics.from_fov(1920, 1080, 0.0)


def test_scale_from_reference() -> None:
    s = scale_from_reference(np.array([0.0, 0.0]), np.array([0.0, 500.0]), 1000.0)
    assert s.mm_per_px == pytest.approx(2.0)
    assert s.to_mm(10.0) == pytest.approx(20.0)
    assert s.to_px(20.0) == pytest.approx(10.0)


def test_scale_corrects_for_a_different_plane() -> None:
    # Object 2 m from the camera, bike plane 2.2 m: the bike plane has 10 % more mm per pixel.
    s = scale_from_reference(np.array([0.0, 0.0]), np.array([500.0, 0.0]), 1000.0, 2000.0, 2200.0)
    assert s.mm_per_px == pytest.approx(2.2)


@pytest.mark.parametrize(
    ("b", "length", "dists"),
    [
        ((0.5, 0.0), 1000.0, (None, None)),
        ((100.0, 0.0), 0.0, (None, None)),
        ((100.0, 0.0), 100.0, (1000.0, None)),
        ((100.0, 0.0), 100.0, (-1.0, 100.0)),
    ],
)
def test_scale_rejects_bad_inputs(
    b: tuple[float, float], length: float, dists: tuple[float | None, float | None]
) -> None:
    with pytest.raises(CalibrationError):
        scale_from_reference(np.array([0.0, 0.0]), np.array(b), length, *dists)


def test_scale_must_be_positive() -> None:
    with pytest.raises(CalibrationError):
        Scale(0.0)
