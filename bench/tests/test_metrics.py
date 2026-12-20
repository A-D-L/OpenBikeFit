"""Metrics on a synthetic pedalling leg (no I/O, no model)."""

from __future__ import annotations

import numpy as np
import pytest

from openbikefit_bench.keypoints import NUM_KEYPOINTS, Kp
from openbikefit_bench.metrics import (
    Track,
    fill_short_gaps,
    joint_angle,
    refine_peak,
    stability_report,
)

THIGH = 420.0
SHIN = 410.0
CRANK = 170.0
HIP = np.array([0.0, 0.0])
BB = np.array([150.0, 603.0])  # bottom bracket, image y down; gives ~145 deg at BDC
FPS = 60.0
RPM = 90.0


def two_link_knee(hip: np.ndarray, ankle: np.ndarray) -> np.ndarray:
    """Knee position for a leg with the knee forward (+x)."""
    d = ankle - hip
    dist = np.linalg.norm(d, axis=-1, keepdims=True)
    a = (THIGH**2 - SHIN**2 + dist**2) / (2 * dist)
    h = np.sqrt(np.clip(THIGH**2 - a**2, 0, None))
    base = hip + a * d / dist
    perp = np.stack([d[..., 1], -d[..., 0]], axis=-1) / dist
    knee = base + h * perp
    other = base - h * perp
    return np.where((knee[..., :1] > other[..., :1]), knee, other)


def synthetic_track(seconds: float = 10.0, noise_px: float = 0.0, seed: int = 0) -> Track:
    rng = np.random.default_rng(seed)
    ts = np.arange(0, seconds, 1 / FPS)
    phase = 2 * np.pi * RPM / 60 * ts
    ankle = BB + CRANK * np.stack([np.sin(phase), np.cos(phase)], axis=1)
    hip = np.repeat(HIP[None], ts.size, axis=0)
    knee = two_link_knee(hip, ankle)
    shoulder = hip + np.array([450.0, -300.0])
    xy = np.full((ts.size, NUM_KEYPOINTS, 2), np.nan)
    conf = np.zeros((ts.size, NUM_KEYPOINTS))
    for kp, pts in {
        Kp.R_HIP: hip,
        Kp.R_KNEE: knee,
        Kp.R_ANKLE: ankle,
        Kp.R_SHOULDER: shoulder,
        Kp.R_TOE: ankle + np.array([120.0, 20.0]),
    }.items():
        xy[:, kp] = pts + rng.normal(0, noise_px, pts.shape)
        conf[:, kp] = 0.9
    return Track(ts=ts, xy=xy, conf=conf)


def expected_bdc() -> float:
    # Max extension is at the farthest ankle position: hip -> bb line extended by the crank.
    dist = np.linalg.norm(BB - HIP) + CRANK
    cos = (THIGH**2 + SHIN**2 - dist**2) / (2 * THIGH * SHIN)
    return float(np.degrees(np.arccos(cos)))


def test_joint_angle_straight_and_right() -> None:
    a, b = np.array([0.0, 0.0]), np.array([1.0, 0.0])
    assert joint_angle(a, b, np.array([2.0, 0.0])) == pytest.approx(180.0)
    assert joint_angle(a, b, np.array([1.0, 1.0])) == pytest.approx(90.0)


def test_refine_peak_recovers_parabola_vertex() -> None:
    x = np.arange(5.0)
    y = -((x - 2.3) ** 2) + 10
    assert refine_peak(y, 2) == pytest.approx(10.0)


def test_fill_short_gaps_only_fills_short_runs() -> None:
    ts = np.arange(10) / 30.0
    v = np.arange(10.0)
    v[[2, 5, 6, 7, 8]] = np.nan
    out = fill_short_gaps(ts, v, max_gap_s=0.07)
    assert out[2] == pytest.approx(2.0)
    assert np.isnan(out[6])


def test_clean_leg_gives_exact_angles_and_cadence() -> None:
    report = stability_report(synthetic_track())
    assert report.side == "right"
    assert report.strokes == pytest.approx(15, abs=1)
    assert report.cadence_rpm == pytest.approx(RPM, rel=0.02)
    assert report.knee_bdc_deg == pytest.approx(expected_bdc(), abs=0.5)
    assert report.knee_bdc_sd_deg < 0.3
    assert report.knee_jitter_deg < 0.2
    assert report.jump_rate == 0.0


def test_noise_shows_up_as_jitter_not_as_bias() -> None:
    clean = stability_report(synthetic_track())
    noisy = stability_report(synthetic_track(noise_px=3.0))
    assert noisy.knee_jitter_deg > 5 * clean.knee_jitter_deg
    assert noisy.knee_bdc_deg == pytest.approx(clean.knee_bdc_deg, abs=2.0)


def test_left_right_swap_counts_as_jump() -> None:
    track = synthetic_track()
    xy = track.xy.copy()
    xy[300, Kp.R_KNEE] += np.array([-250.0, 0.0])
    report = stability_report(Track(track.ts, xy, track.conf))
    assert report.jump_rate > 0.0
