from __future__ import annotations

import math

import numpy as np
import pytest
from openbikefit import simulation as sim
from openbikefit.domain.errors import InsufficientDataError, InvalidTrackError
from openbikefit.domain.kinematics import (
    OneEuroFilter,
    Track,
    angle_series,
    cadence_rpm,
    fill_short_gaps,
    filmed_side,
    jitter,
    jump_rate,
    phase_offset_s,
    refine_peak,
    smooth,
    smoothing_window,
    stroke_peaks,
)
from openbikefit.domain.skeleton import NUM_KEYPOINTS, Kp


def test_track_validation() -> None:
    with pytest.raises(InvalidTrackError):
        Track(
            ts=np.array([0.0, 0.0]),
            xy=np.zeros((2, NUM_KEYPOINTS, 2)),
            conf=np.zeros((2, NUM_KEYPOINTS)),
        )
    with pytest.raises(InvalidTrackError):
        Track(
            ts=np.array([0.0]),
            xy=np.zeros((2, NUM_KEYPOINTS, 2)),
            conf=np.zeros((2, NUM_KEYPOINTS)),
        )
    empty = Track.from_poses([], [])
    assert len(empty) == 0
    assert empty.duration_s == 0.0


@pytest.mark.parametrize("near", ["left", "right"])
def test_filmed_side(near: str) -> None:
    t = sim.track(2.0, 30.0, near=near)  # type: ignore[arg-type]
    assert filmed_side(t) == near


def test_fill_short_gaps_only_interior_and_short() -> None:
    ts = np.arange(10) / 100.0  # 100 fps
    v = np.arange(10, dtype=np.float64)
    v[[0, 3, 4, 7]] = np.nan
    out = fill_short_gaps(ts, v, max_gap_s=0.05)
    assert np.isnan(out[0])  # edge stays missing
    np.testing.assert_allclose(out[[3, 4, 7]], [3.0, 4.0, 7.0])
    long_gap = np.arange(10, dtype=np.float64)
    long_gap[2:8] = np.nan
    assert np.isnan(fill_short_gaps(ts, long_gap, max_gap_s=0.05)[2:8]).all()


@pytest.mark.parametrize(("rpm", "fps"), [(60.0, 30.0), (90.0, 60.0), (120.0, 60.0)])
def test_strokes_and_cadence(rpm: float, fps: float) -> None:
    t = sim.track(20.0, fps, m=sim.Motion(cadence_rpm=rpm))
    a = angle_series(t, "left")
    peaks = stroke_peaks(t.ts, a.knee)
    expected = 20.0 * rpm / 60.0
    assert abs(peaks.size - expected) <= 1
    assert cadence_rpm(t.ts, peaks) == pytest.approx(rpm, rel=0.02)


def test_variable_frame_rate_uses_timestamps() -> None:
    t = sim.track(20.0, 30.0, m=sim.Motion(cadence_rpm=80.0), fps_jitter=0.4)
    peaks = stroke_peaks(t.ts, angle_series(t, "left").knee)
    assert cadence_rpm(t.ts, peaks) == pytest.approx(80.0, rel=0.03)


def test_bdc_matches_ground_truth_with_subframe_refinement() -> None:
    g = sim.RiderGeometry()
    truth = sim.knee_flexion_at_bdc(g)
    t = sim.track(10.0, 30.0, g=g)
    a = angle_series(t, "left")
    peaks = stroke_peaks(t.ts, a.knee)
    refined = np.array([180.0 - refine_peak(a.knee, int(i)) for i in peaks])
    raw = 180.0 - a.knee[peaks]
    assert np.median(np.abs(refined - truth)) < 0.3
    assert np.median(np.abs(refined - truth)) <= np.median(np.abs(raw - truth))


def test_refine_peak_on_parabola() -> None:
    x = np.arange(5, dtype=np.float64)
    y = -((x - 2.3) ** 2) + 10.0
    assert refine_peak(y, 2) == pytest.approx(10.0)
    assert refine_peak(y, 0) == y[0]


def test_no_strokes_on_still_rider() -> None:
    t = sim.track(5.0, 30.0, m=sim.Motion(cadence_rpm=0.0))
    assert stroke_peaks(t.ts, angle_series(t, "left").knee).size == 0


def test_jitter_and_smoothing() -> None:
    clean = sim.track(10.0, 60.0)
    noisy = sim.track(10.0, 60.0, m=sim.Motion(noise_px=3.0, seed=1))
    a_clean, a_noisy = angle_series(clean, "left"), angle_series(noisy, "left")
    peaks = stroke_peaks(clean.ts, a_clean.knee)
    w = smoothing_window(clean.ts, peaks)
    assert jitter(a_clean.knee, w) < 0.1
    assert jitter(a_noisy.knee, w) > 0.3
    smoothed = smooth(a_noisy.knee, w)
    assert np.nanstd(smoothed - a_clean.knee) < np.nanstd(a_noisy.knee - a_clean.knee)


def test_jump_rate_detects_swaps() -> None:
    t = sim.track(4.0, 30.0)
    assert jump_rate(t, "left") == 0.0
    xy = t.xy.copy()
    xy[::10, [Kp.L_KNEE, Kp.R_KNEE]] = xy[::10, [Kp.R_KNEE, Kp.L_KNEE]]
    swapped = Track(ts=t.ts, xy=xy, conf=t.conf)
    assert jump_rate(swapped, "left") > 0.05


def test_one_euro_filter() -> None:
    f = OneEuroFilter(min_cutoff_hz=1.0, beta=0.0)
    rng = np.random.default_rng(0)
    raw = 100.0 + rng.normal(0.0, 2.0, 300)
    out = np.array([f(i / 60.0, float(v)) for i, v in enumerate(raw)])
    assert np.std(out[50:]) < np.std(raw[50:]) / 2
    assert f(10.0, float("nan")) == pytest.approx(out[-1])
    f.reset()
    assert f(0.0, 5.0) == 5.0


@pytest.mark.parametrize("delay", [0.0, 0.25, -0.4])
def test_phase_offset_recovers_a_delay(delay: float) -> None:
    ts = np.arange(0.0, 20.0, 1.0 / 60.0)
    a = np.sin(2.0 * math.pi * 1.5 * ts) + 0.3 * np.sin(2.0 * math.pi * 0.37 * ts)
    b = np.sin(2.0 * math.pi * 1.5 * (ts - delay)) + 0.3 * np.sin(
        2.0 * math.pi * 0.37 * (ts - delay)
    )
    assert phase_offset_s(ts, a, ts, b, max_offset_s=1.0) == pytest.approx(-delay, abs=0.01)


def test_phase_offset_needs_overlap() -> None:
    ts = np.arange(0.0, 1.0, 0.01)
    with pytest.raises(InsufficientDataError):
        phase_offset_s(ts, ts, ts, ts, max_offset_s=2.0)
