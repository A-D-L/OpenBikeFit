"""Comparison logic of the parity bench, on simulated poses (no model, no GPU)."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
from openbikefit import simulation
from openbikefit.domain.kinematics import CONF_THRESHOLD
from openbikefit.domain.skeleton import Kp, Pose

from openbikefit_bench.parity import (
    ANGLE_P95_MAX_DEG,
    DETECTION_AGREEMENT_MIN,
    KEYPOINT_P99_MAX_THIGH,
    check,
    compare,
    compare_analyses,
    limits_from_floor,
)


def poses(n: int = 60) -> list[Pose | None]:
    g, m = simulation.RiderGeometry(), simulation.Motion()
    return [simulation.pose_at(i / 30.0, g, m, "left") for i in range(n)]


def moved(pose: Pose | None, kp: Kp, dx: float) -> Pose | None:
    if pose is None:
        return None
    xy = pose.xy.copy()
    xy[kp, 0] += dx
    return replace(pose, xy=xy)


def test_identical_runs_have_no_gap() -> None:
    base = poses()
    c = compare(base, list(base), CONF_THRESHOLD)
    assert c.detection_agreement == 1.0
    assert c.keypoint_px["max"] == 0.0
    assert all(a["max"] == 0.0 for a in c.angles_deg.values())
    assert check("gpu", c, limits_from_floor(c)) == []


def test_a_shifted_knee_fails_on_the_named_limits() -> None:
    base = poses()
    shifted = [moved(p, Kp.L_KNEE, 20.0) for p in base]  # about 5 % of the thigh
    c = compare(base, shifted, CONF_THRESHOLD)
    floor = compare(base, list(base), CONF_THRESHOLD)
    failures = check("gpu", c, limits_from_floor(floor))
    assert any("keypoint gap p99" in f for f in failures)
    assert any("knee_flexion p95" in f for f in failures)
    assert not any("back_angle" in f for f in failures)  # the knee is not in the back angle


def test_a_sub_bin_shift_passes() -> None:
    base = poses()
    shifted = [moved(p, Kp.L_KNEE, 0.5) for p in base]  # one SimCC bin is 2-3 source px
    c = compare(base, shifted, CONF_THRESHOLD)
    assert c.keypoint_thigh["p99"] is not None
    assert c.keypoint_thigh["p99"] < KEYPOINT_P99_MAX_THIGH
    assert check("gpu", c, limits_from_floor(c)) == []


def test_detection_disagreements_are_counted() -> None:
    base = poses(100)
    other = list(base)
    other[7] = None
    c = compare(base, other, CONF_THRESHOLD)
    assert c.detection_disagreements == [7]
    assert c.detection_agreement == 1 - 1 / 100
    assert c.detection_agreement < DETECTION_AGREEMENT_MIN
    floor = limits_from_floor(compare(base, list(base), CONF_THRESHOLD))
    assert any("detection agreement" in f for f in check("gpu", c, floor))


def test_a_noisy_cpu_floor_raises_the_limits() -> None:
    base = poses()
    noisy = compare(base, [moved(p, Kp.L_KNEE, 3.0) for p in base], CONF_THRESHOLD)
    limits = limits_from_floor(noisy)
    assert limits.angle_p95_max_deg > ANGLE_P95_MAX_DEG
    assert check("gpu", noisy, limits) == []  # the GPU may be as noisy as the CPU itself


def _analysis(knee: float, direction: int) -> SimpleNamespace:
    metric = SimpleNamespace(unit="deg", median=knee)
    advice = SimpleNamespace(kind="saddle_height", direction=direction, rationale="knee_low")
    return SimpleNamespace(
        metrics={"knee_bdc": metric}, recommendations=[advice] if direction else []
    )


def test_advice_flipping_at_a_boundary_is_a_note() -> None:
    out = compare_analyses(_analysis(34.95, 1), _analysis(35.05, 0))
    assert out.failures == []
    assert len(out.notes) == 1


def test_a_metric_gap_fails() -> None:
    out = compare_analyses(_analysis(34.0, 1), _analysis(35.0, 1))
    assert out.failures == ["metric knee_bdc: gap 1.000 deg > 0.3 deg"]
    assert not np.isnan(out.metric_gaps["knee_bdc"]["gap"])
