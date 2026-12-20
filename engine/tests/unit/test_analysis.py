from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pytest
from openbikefit import simulation as sim
from openbikefit.domain.analysis import ALGORITHM_VERSION, BACK, KNEE_BDC, analyze
from openbikefit.domain.camera import Scale
from openbikefit.domain.entities import PositionRevision, adjustment
from openbikefit.domain.errors import InsufficientDataError
from openbikefit.domain.fit import MetricRange, Profile, Range, Verdict
from openbikefit.domain.kinematics import Track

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


def test_adjustment_between_revisions() -> None:
    now = datetime.now(UTC)
    a = PositionRevision("a", "p", now, {"saddle_height": 720.0, "stem": 100.0})
    b = PositionRevision("b", "p", now, {"saddle_height": 725.0, "stem": 100.0, "spacers": 10.0})
    assert adjustment(a, b) == {"saddle_height": 5.0}
