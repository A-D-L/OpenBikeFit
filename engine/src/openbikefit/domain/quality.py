"""Confidence index of a measurement (ARCHITECTURE.md §16, issue #11).

Every measure shown to the user carries this index. Below the threshold there is no
recommendation: a wrong advice in millimetres is worse than no advice.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import numpy as np

# Weights of each component in the combined score (they sum to 1).
WEIGHT_KEYPOINTS = 0.3
WEIGHT_REPEATABILITY = 0.35
WEIGHT_STROKES = 0.2
WEIGHT_FRAMING = 0.15

# Component scales: the score of a component is 1 at "good" and 0 at "bad", linear in between.
KEYPOINT_CONF_GOOD = 0.85
KEYPOINT_CONF_BAD = 0.4
BDC_SD_GOOD_DEG = 1.0
BDC_SD_BAD_DEG = 4.0
STROKES_GOOD = 20
STROKES_BAD = 3
DETECTION_GOOD = 0.98
DETECTION_BAD = 0.7
JUMP_RATE_BAD = 0.05
LEG_HEIGHT_GOOD = 0.35  # hip-to-ankle length as a share of the image height
LEG_HEIGHT_BAD = 0.12

# Hard gates for recommendations, independent of the combined score.
RECOMMENDATION_MIN_SCORE = 0.6
RECOMMENDATION_MIN_STROKES = 10
RECOMMENDATION_MAX_BDC_SD_DEG = 2.5
# Below this, the knee at the bottom of the stroke falls between frames: at 90 rpm a stroke
# lasts 0.67 s, so 20 frames/s still gives about 13 samples per stroke.
RECOMMENDATION_MIN_FPS = 20.0
HIGH_SCORE = 0.8


class QualityLevel(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class QualityIssue(StrEnum):
    LOW_KEYPOINT_CONFIDENCE = "low_keypoint_confidence"
    UNSTABLE_BETWEEN_STROKES = "unstable_between_strokes"
    TOO_FEW_STROKES = "too_few_strokes"
    RIDER_OFTEN_LOST = "rider_often_lost"
    LEFT_RIGHT_SWAPS = "left_right_swaps"
    RIDER_TOO_SMALL = "rider_too_small"
    LOW_FRAME_RATE = "low_frame_rate"


@dataclass(frozen=True, slots=True)
class QualityInputs:
    mean_keypoint_conf: float  # filmed-side hip, knee, ankle
    bdc_sd_deg: float  # stroke-to-stroke standard deviation of the knee at BDC
    strokes: int
    detection_rate: float  # share of frames where hip, knee and ankle are all confident
    jump_rate: float
    leg_height_ratio: float  # median hip-ankle distance / image height
    fps: float = float("inf")  # median frame rate of the track (from timestamps)


@dataclass(frozen=True, slots=True)
class QualityReport:
    score: float  # 0-1
    level: QualityLevel
    components: dict[str, float]
    issues: tuple[QualityIssue, ...]
    can_recommend: bool


def _ramp(value: float, bad: float, good: float) -> float:
    """1 at ``good``, 0 at ``bad``, linear in between; works whichever of the two is larger."""
    if not np.isfinite(value):
        return 0.0
    t = (value - bad) / (good - bad)
    return float(np.clip(t, 0.0, 1.0))


def assess(q: QualityInputs) -> QualityReport:
    keypoints = _ramp(q.mean_keypoint_conf, KEYPOINT_CONF_BAD, KEYPOINT_CONF_GOOD)
    repeatability = _ramp(q.bdc_sd_deg, BDC_SD_BAD_DEG, BDC_SD_GOOD_DEG)
    strokes = _ramp(float(q.strokes), STROKES_BAD, STROKES_GOOD)
    framing = min(
        _ramp(q.detection_rate, DETECTION_BAD, DETECTION_GOOD),
        _ramp(q.jump_rate, JUMP_RATE_BAD, 0.0),
        _ramp(q.leg_height_ratio, LEG_HEIGHT_BAD, LEG_HEIGHT_GOOD),
    )
    components = {
        "keypoints": keypoints,
        "repeatability": repeatability,
        "strokes": strokes,
        "framing": framing,
    }
    score = (
        WEIGHT_KEYPOINTS * keypoints
        + WEIGHT_REPEATABILITY * repeatability
        + WEIGHT_STROKES * strokes
        + WEIGHT_FRAMING * framing
    )

    issues: list[QualityIssue] = []
    if keypoints < 0.5:
        issues.append(QualityIssue.LOW_KEYPOINT_CONFIDENCE)
    if not np.isfinite(q.bdc_sd_deg) or q.bdc_sd_deg > RECOMMENDATION_MAX_BDC_SD_DEG:
        issues.append(QualityIssue.UNSTABLE_BETWEEN_STROKES)
    if q.strokes < RECOMMENDATION_MIN_STROKES:
        issues.append(QualityIssue.TOO_FEW_STROKES)
    if _ramp(q.detection_rate, DETECTION_BAD, DETECTION_GOOD) < 0.5:
        issues.append(QualityIssue.RIDER_OFTEN_LOST)
    if np.isfinite(q.jump_rate) and q.jump_rate > JUMP_RATE_BAD / 2:
        issues.append(QualityIssue.LEFT_RIGHT_SWAPS)
    if _ramp(q.leg_height_ratio, LEG_HEIGHT_BAD, LEG_HEIGHT_GOOD) < 0.5:
        issues.append(QualityIssue.RIDER_TOO_SMALL)
    fast_enough = not np.isnan(q.fps) and q.fps >= RECOMMENDATION_MIN_FPS
    if not fast_enough:
        issues.append(QualityIssue.LOW_FRAME_RATE)

    can_recommend = (
        score >= RECOMMENDATION_MIN_SCORE
        and q.strokes >= RECOMMENDATION_MIN_STROKES
        and np.isfinite(q.bdc_sd_deg)
        and q.bdc_sd_deg <= RECOMMENDATION_MAX_BDC_SD_DEG
        and fast_enough
    )
    if score >= HIGH_SCORE and can_recommend:
        level = QualityLevel.HIGH
    elif can_recommend:
        level = QualityLevel.MEDIUM
    else:
        level = QualityLevel.LOW
    return QualityReport(
        score=float(score),
        level=level,
        components=components,
        issues=tuple(issues),
        can_recommend=bool(can_recommend),
    )
