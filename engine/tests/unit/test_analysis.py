from __future__ import annotations

import numpy as np
import pytest
from openbikefit import simulation as sim
from openbikefit.domain.analysis import (
    ALGORITHM_VERSION,
    ANKLE_MAX,
    ANKLE_MIN,
    BACK,
    HIP_CLOSED,
    HIP_OPEN,
    HIP_ROM,
    HIP_TRAVEL,
    KNEE_BDC,
    SHOULDER,
    analyze,
)
from openbikefit.domain.camera import Scale
from openbikefit.domain.entities import adjustment
from openbikefit.domain.errors import InsufficientDataError
from openbikefit.domain.fit import MetricRange, Profile, Range, Verdict
from openbikefit.domain.kinematics import Track
from openbikefit.domain.skeleton import Kp

PROFILE = Profile(
    id="test",
    name="Test",
    description="",
    ranges={
        KNEE_BDC: MetricRange(KNEE_BDC, Range(30.0, 40.0), "deg", ("test",)),
        BACK: MetricRange(BACK, Range(35.0, 50.0), "deg", ("test",)),
    },
)


def test_analysis_on_synthetic_rider() -> None:
    g = sim.RiderGeometry()
    t = sim.track(20.0, 60.0, g=g, m=sim.Motion(noise_px=1.0, seed=3))
    r = analyze(t, PROFILE, image_height=1080, scale=Scale(1.0))
    assert r.algorithm_version == ALGORITHM_VERSION
    assert r.side == "left"
    assert r.strokes == pytest.approx(30, abs=1)
    assert r.cadence_rpm == pytest.approx(90.0, rel=0.02)
    assert r.metrics[KNEE_BDC].median == pytest.approx(sim.knee_flexion_at_bdc(g), abs=1.0)
    assert r.metrics[BACK].median == pytest.approx(g.back_angle_deg, abs=1.0)
    assert r.thigh_px == pytest.approx(g.thigh, rel=0.01)
    assert r.quality.can_recommend
    knee = next(f for f in r.findings if f.metric == KNEE_BDC)
    assert knee.verdict is Verdict.IN_RANGE
    assert r.recommendations[0].direction == 0


def test_bent_knee_gives_a_raise_in_mm() -> None:
    g = sim.RiderGeometry(bottom_bracket=(650.0, 1030.0))  # saddle too low
    t = sim.track(20.0, 60.0, g=g)
    r = analyze(t, PROFILE, image_height=1080, scale=Scale(0.5))
    rec = r.recommendations[0]
    assert rec.direction == 1
    assert rec.change_mm is not None
    # Applying the advice must bring the knee back in range: check on the geometry itself.
    raised = sim.RiderGeometry(bottom_bracket=(650.0, 1030.0 + rec.change_mm / 0.5))
    assert 30.0 <= sim.knee_flexion_at_bdc(raised) <= 40.0 + 1.0


def test_short_recording_cannot_recommend() -> None:
    t = sim.track(3.0, 30.0)
    r = analyze(t, PROFILE, image_height=1080)
    assert not r.quality.can_recommend
    assert r.recommendations == ()


def test_too_few_frames() -> None:
    with pytest.raises(InsufficientDataError):
        analyze(sim.track(0.1, 30.0), PROFILE, image_height=1080)


def test_lost_rider_lowers_quality() -> None:
    t = sim.track(20.0, 30.0)
    conf = t.conf.copy()
    conf[::3] = 0.1
    r = analyze(Track(ts=t.ts, xy=t.xy, conf=conf), PROFILE, image_height=1080)
    assert r.quality.components["framing"] < 0.5


def test_metrics_values_per_stroke_are_finite() -> None:
    r = analyze(sim.track(10.0, 60.0), PROFILE, image_height=1080)
    assert np.isfinite(r.metrics[KNEE_BDC].values).all()


def test_adjustment_between_analyses() -> None:
    a = {"saddle_height": 720.0, "stem": 100.0}
    b = {"saddle_height": 725.0, "stem": 100.0, "spacers": 10.0}
    assert adjustment(a, b) == {"saddle_height": 5.0}


def _bobbing(travel_px: float, noise_px: float, drift_px: float = 0.0) -> Track:
    """The synthetic rider, whose hip point goes up and down at each stroke and slowly drifts."""
    t = sim.track(30.0, 30.0, m=sim.Motion(noise_px=noise_px, seed=5))
    xy = t.xy.copy()
    wave = travel_px / 2.0 * np.sin(2.0 * np.pi * 1.5 * t.ts)  # 90 rpm
    xy[:, Kp.L_HIP, 1] += wave + drift_px * t.ts / t.ts[-1]
    return Track(ts=t.ts, xy=xy, conf=t.conf)


@pytest.mark.parametrize("noise", [0.0, 2.0, 4.0])
def test_hip_travel_is_not_inflated_by_noise_or_drift(noise: float) -> None:
    track = _bobbing(travel_px=20.0, noise_px=noise, drift_px=40.0)
    in_mm = analyze(track, PROFILE, image_height=1080, scale=Scale(0.5)).metrics[HIP_TRAVEL]
    assert in_mm.unit == "mm"
    assert in_mm.median == pytest.approx(10.0, abs=0.7)
    relative = analyze(track, PROFILE, image_height=1080).metrics[HIP_TRAVEL]
    assert relative.unit == "%"
    assert relative.median == pytest.approx(100.0 * 20.0 / 420.0, abs=0.4)


def test_hip_travel_ignores_a_jumping_keypoint() -> None:
    track = _bobbing(travel_px=20.0, noise_px=1.0)
    xy = track.xy.copy()
    xy[::40, Kp.L_HIP, 1] += 200.0
    r = analyze(Track(track.ts, xy, track.conf), PROFILE, 1080, scale=Scale(0.5))
    assert r.metrics[HIP_TRAVEL].median == pytest.approx(10.0, abs=1.5)


def test_hip_travel_needs_enough_strokes() -> None:
    r = analyze(sim.track(5.0, 30.0), PROFILE, image_height=1080, scale=Scale(0.5))
    assert np.isnan(r.metrics[HIP_TRAVEL].median)


@pytest.mark.parametrize("facing", [1, -1])
def test_measures_for_information(facing: int) -> None:
    g = sim.RiderGeometry(
        facing=facing, bottom_bracket=(500.0 + 150.0 * facing, 1060.0), elbow_flexion_deg=0.0
    )
    r = analyze(sim.track(20.0, 60.0, g=g), PROFILE, image_height=1080)
    # Straight arms: the wrist is on the line of the upper arm.
    assert r.metrics[SHOULDER].median == pytest.approx(180.0 - g.shoulder_angle_deg, abs=0.5)
    assert r.metrics[HIP_ROM].median == pytest.approx(
        r.metrics[HIP_OPEN].median - r.metrics[HIP_CLOSED].median, abs=0.5
    )
    assert 0.0 < r.metrics[ANKLE_MIN].median < r.metrics[ANKLE_MAX].median < 180.0
    assert {f.metric for f in r.findings} == {KNEE_BDC, BACK}  # no verdict without a range
