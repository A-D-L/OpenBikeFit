from __future__ import annotations

from dataclasses import replace

import pytest
from openbikefit.domain.camera import Scale
from openbikefit.domain.fit import (
    MIN_SADDLE_CHANGE_MM,
    MetricRange,
    Range,
    Verdict,
    evaluate,
    knee_flexion_target,
    recommend_saddle_height,
    saddle_height_change,
)
from openbikefit.domain.quality import (
    QualityInputs,
    QualityIssue,
    QualityLevel,
    assess,
)

GOOD = QualityInputs(
    mean_keypoint_conf=0.92,
    bdc_sd_deg=0.6,
    strokes=30,
    detection_rate=1.0,
    jump_rate=0.0,
    leg_height_ratio=0.5,
    fps=30.0,
)
KNEE = MetricRange("knee_bdc_flexion", Range(30.0, 40.0), "deg", ("test",))


def test_good_recording_is_high_quality() -> None:
    r = assess(GOOD)
    assert r.level is QualityLevel.HIGH
    assert r.can_recommend
    assert r.issues == ()
    assert r.score == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("change", "issue"),
    [
        ({"strokes": 5}, QualityIssue.TOO_FEW_STROKES),
        ({"bdc_sd_deg": 3.5}, QualityIssue.UNSTABLE_BETWEEN_STROKES),
        ({"bdc_sd_deg": float("nan")}, QualityIssue.UNSTABLE_BETWEEN_STROKES),
        # 94 frames in 30 s from a phone link that dropped frames (user test, 2026-12-20)
        ({"fps": 3.7}, QualityIssue.LOW_FRAME_RATE),
    ],
)
def test_hard_gates_block_recommendations(change: dict[str, float], issue: QualityIssue) -> None:
    r = assess(replace(GOOD, **change))  # type: ignore[arg-type]
    assert not r.can_recommend
    assert r.level is QualityLevel.LOW
    assert issue in r.issues


@pytest.mark.parametrize(
    ("change", "issue"),
    [
        ({"mean_keypoint_conf": 0.5}, QualityIssue.LOW_KEYPOINT_CONFIDENCE),
        ({"detection_rate": 0.75}, QualityIssue.RIDER_OFTEN_LOST),
        ({"jump_rate": 0.04}, QualityIssue.LEFT_RIGHT_SWAPS),
        ({"leg_height_ratio": 0.15}, QualityIssue.RIDER_TOO_SMALL),
    ],
)
def test_issues_are_reported(change: dict[str, float], issue: QualityIssue) -> None:
    r = assess(replace(GOOD, **change))  # type: ignore[arg-type]
    assert issue in r.issues
    assert r.score < 1.0


def test_score_is_monotonic_in_repeatability() -> None:
    scores = [assess(replace(GOOD, bdc_sd_deg=sd)).score for sd in (0.5, 1.5, 2.5, 3.5, 5.0)]
    assert scores == sorted(scores, reverse=True)


def test_range_and_evaluate() -> None:
    with pytest.raises(ValueError, match="above"):
        Range(2.0, 1.0)
    assert evaluate("k", 35.0, KNEE).verdict is Verdict.IN_RANGE
    assert evaluate("k", 35.0, KNEE).distance_to_edge == pytest.approx(5.0)
    below = evaluate("k", 27.0, KNEE)
    assert below.verdict is Verdict.BELOW
    assert below.distance_to_edge == pytest.approx(-3.0)
    assert evaluate("k", 44.0, KNEE).verdict is Verdict.ABOVE
    assert evaluate("k", float("nan"), KNEE).verdict is Verdict.UNKNOWN


def test_knee_target() -> None:
    r = Range(30.0, 40.0)
    assert knee_flexion_target(35.0, r) == 35.0
    assert knee_flexion_target(45.0, r) == 38.0
    assert knee_flexion_target(20.0, r) == 32.0
    assert knee_flexion_target(20.0, Range(30.0, 32.0)) == 31.0  # never past the middle


def test_saddle_change_sign_and_size() -> None:
    # Less flexion = longer hip-ankle distance = raise the saddle.
    assert saddle_height_change(420.0, 410.0, 45.0, 38.0) > 0
    assert saddle_height_change(420.0, 410.0, 25.0, 32.0) < 0
    # Around 145° interior, one degree is about 2 mm of hip-ankle distance for a 42/41 cm leg.
    per_degree = saddle_height_change(420.0, 410.0, 36.0, 35.0)
    assert 1.8 < per_degree < 2.6


def test_recommendation_in_mm() -> None:
    rec = recommend_saddle_height(45.0, 420.0, 410.0, Range(30.0, 40.0), Scale(1.0))
    assert rec.direction == 1
    assert rec.change_mm is not None
    assert rec.change_mm > MIN_SADDLE_CHANGE_MM
    assert rec.change_mm == round(rec.change_mm)
    assert rec.rationale == "knee_too_bent"


def test_recommendation_without_scale_gives_direction_only() -> None:
    rec = recommend_saddle_height(25.0, 420.0, 410.0, Range(30.0, 40.0), None)
    assert rec.change_mm is None
    assert rec.direction == -1
    assert rec.rationale == "knee_too_straight"


def test_in_range_and_tiny_changes_mean_keep() -> None:
    keep = recommend_saddle_height(35.0, 420.0, 410.0, Range(30.0, 40.0), Scale(1.0))
    assert (keep.direction, keep.change_mm, keep.rationale) == (0, 0.0, "knee_in_range")
    tiny = recommend_saddle_height(40.4, 42.0, 41.0, Range(30.0, 40.0), Scale(1.0))
    assert (tiny.direction, tiny.rationale) == (0, "change_below_noise")
