"""Fit profiles, range checks and recommendations (issues #15, #17, #18).

Profiles are data: open, editable and sourced. They are loaded by an adapter; the domain only
knows their shape. Advice is given as ranges, never to the degree (docs/spikes/S7).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum

from openbikefit.domain.camera import Scale
from openbikefit.domain.geometry import third_side

# When the knee is outside its range, aim this far inside the nearest edge (never past the middle).
TARGET_MARGIN_DEG = 2.0
# Smallest saddle change worth suggesting; below it the measurement noise dominates.
MIN_SADDLE_CHANGE_MM = 3.0
# Saddle moves are suggested in steps of this size.
SADDLE_STEP_MM = 1.0


@dataclass(frozen=True, slots=True)
class Range:
    low: float
    high: float

    def __post_init__(self) -> None:
        if self.low > self.high:
            raise ValueError(f"range low {self.low} is above high {self.high}")

    @property
    def middle(self) -> float:
        return (self.low + self.high) / 2.0

    def contains(self, value: float) -> bool:
        return self.low <= value <= self.high


@dataclass(frozen=True, slots=True)
class MetricRange:
    """Target range of one metric with where it comes from."""

    metric: str
    range: Range
    unit: str
    sources: tuple[str, ...]
    note: str = ""


class Evidence(StrEnum):
    """docs/BIKEFITTING.md: study (S), clinical review or consensus (CR), practitioner lore (PL)."""

    STUDY = "S"
    CLINICAL = "CR"
    PRACTICE = "PL"


class Basis(StrEnum):
    DYNAMIC = "dynamic"  # ranges measured while pedalling, as the app does
    STATIC_CONVERTED = "static_converted"  # static ranges shifted to dynamic (approximate)


class Area(StrEnum):
    """Where an adjustment is made; approaches differ in the order they work through them."""

    FEET = "feet"  # cleats, float, stance, shims
    SADDLE = "saddle"  # height, setback, tilt, model
    COCKPIT = "cockpit"  # bar height, stem, hoods
    CRANKS = "cranks"
    RIDING = "riding"  # gearing, cadence, volume: not the bike


DEFAULT_ORDER = (Area.SADDLE, Area.FEET, Area.COCKPIT, Area.CRANKS, Area.RIDING)


@dataclass(frozen=True, slots=True)
class Approach:
    """A school of thought in bike fitting (docs/BIKEFITTING.md §2)."""

    school: str  # stable code, e.g. "dynamic", "holmes", "hogg"
    philosophy: str
    evidence: Evidence
    basis: Basis = Basis.DYNAMIC
    static_offset_deg: float = 0.0  # added to static knee targets (Basis.STATIC_CONVERTED)
    order: tuple[Area, ...] = DEFAULT_ORDER
    needs: tuple[str, ...] = ()  # views or data beyond the side video: "rear", "front"…


@dataclass(frozen=True, slots=True)
class Profile:
    id: str
    name: str
    description: str
    ranges: dict[str, MetricRange] = field(default_factory=lambda: {})
    approach: Approach | None = None


class Verdict(StrEnum):
    BELOW = "below"
    IN_RANGE = "in_range"
    ABOVE = "above"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Finding:
    metric: str
    value: float
    range: Range
    verdict: Verdict
    distance_to_edge: float  # >0 inside the range (margin), <0 outside (how far)


def evaluate(metric: str, value: float, target: MetricRange) -> Finding:
    r = target.range
    if math.isnan(value):
        return Finding(metric, value, r, Verdict.UNKNOWN, float("nan"))
    if value < r.low:
        return Finding(metric, value, r, Verdict.BELOW, value - r.low)
    if value > r.high:
        return Finding(metric, value, r, Verdict.ABOVE, r.high - value)
    return Finding(metric, value, r, Verdict.IN_RANGE, min(value - r.low, r.high - value))


class RecommendationKind(StrEnum):
    SADDLE_HEIGHT = "saddle_height"


@dataclass(frozen=True, slots=True)
class Recommendation:
    kind: RecommendationKind
    change_mm: float | None  # positive = raise; None when the scale is unknown
    direction: int  # +1 raise, -1 lower, 0 keep
    current_value: float
    target_value: float
    rationale: str  # stable code, translated by the interface


def knee_flexion_target(current_flexion: float, target: Range) -> float:
    """Flexion to aim for: unchanged inside the range, else a margin inside the nearest edge."""
    if target.contains(current_flexion):
        return current_flexion
    if current_flexion < target.low:
        return min(target.low + TARGET_MARGIN_DEG, target.middle)
    return max(target.high - TARGET_MARGIN_DEG, target.middle)


def saddle_height_change(
    thigh: float, shin: float, current_flexion_deg: float, target_flexion_deg: float
) -> float:
    """Change of the hip-ankle distance, in the units of ``thigh`` and ``shin``.

    Law of cosines on the hip-knee-ankle triangle at bottom dead centre. A positive value means
    the leg must extend further: raise the saddle. The saddle moves along the seat tube, not along
    the hip-ankle line, and the ankle compensates part of the change: this is a first-order
    estimate, to be checked by a new recording.
    """
    current = third_side(thigh, shin, 180.0 - current_flexion_deg)
    target = third_side(thigh, shin, 180.0 - target_flexion_deg)
    return target - current


def recommend_saddle_height(
    knee_bdc_flexion: float,
    thigh_px: float,
    shin_px: float,
    target: Range,
    scale: Scale | None,
) -> Recommendation:
    aim = knee_flexion_target(knee_bdc_flexion, target)
    if aim == knee_bdc_flexion:
        return Recommendation(
            RecommendationKind.SADDLE_HEIGHT,
            0.0 if scale else None,
            0,
            knee_bdc_flexion,
            aim,
            "knee_in_range",
        )
    delta_px = saddle_height_change(thigh_px, shin_px, knee_bdc_flexion, aim)
    direction = 1 if delta_px > 0 else -1
    rationale = "knee_too_bent" if direction > 0 else "knee_too_straight"
    if scale is None:
        return Recommendation(
            RecommendationKind.SADDLE_HEIGHT, None, direction, knee_bdc_flexion, aim, rationale
        )
    mm = round(scale.to_mm(delta_px) / SADDLE_STEP_MM) * SADDLE_STEP_MM
    if abs(mm) < MIN_SADDLE_CHANGE_MM:
        return Recommendation(
            RecommendationKind.SADDLE_HEIGHT, 0.0, 0, knee_bdc_flexion, aim, "change_below_noise"
        )
    return Recommendation(
        RecommendationKind.SADDLE_HEIGHT, float(mm), direction, knee_bdc_flexion, aim, rationale
    )
