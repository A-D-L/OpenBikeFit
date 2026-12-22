"""Complete advice: symptoms combined with the measured position (docs/BIKEFITTING.md §3-§5).

Principles, from the literature review:

* Measurement before symptom: the *direction* of a change (raise or lower) comes from the
  measured angles; the symptom chooses *what* to look at first.
* A cause is a hypothesis: supported, not supported or contradicted by the measurement, or not
  checkable from the video. It is never a diagnosis.
* One change at a time, in small steps, then a new recording. The approach (school of thought)
  sets the order in which areas are adjusted.
* Any red flag: no position advice at all, see a health professional.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum

from openbikefit.domain.analysis import (
    ANKLE_BDC,
    ANKLE_ROM,
    BACK,
    ELBOW,
    HIP_CLOSED,
    KNEE_BDC,
    KNEE_TDC,
)
from openbikefit.domain.fit import DEFAULT_ORDER, Area, Evidence, Profile, Range
from openbikefit.domain.symptoms import (
    LONG_STANDING_WEEKS,
    STRONG_PAIN,
    BodySide,
    RecentChange,
    Symptom,
    SymptomReport,
    Trigger,
    Zone,
)

# Practitioner thresholds (PL, docs §3), used when the profile has no range for the metric.
KNEE_BDC_RANGE = Range(33.0, 43.0)  # dynamic, low intensity (Swart & Holliday 2019)
KNEE_TDC_HIGH = 115.0  # flexion at the top of the stroke above this: very closed knee
HIP_CLOSED_LOW = 45.0  # torso-thigh angle at the top below this: closed hip
ELBOW_LOCKED = 10.0  # elbow flexion below this: straight arms, weight on the hands
BACK_LOW = 35.0  # trunk angle to horizontal below this: low front end
ANKLE_ROM_HIGH = 50.0  # ankle range of motion above this: reaching with the toes (PL)
SADDLE_STEP_MAX_MM = 10.0  # at most this per session (docs §3)


class Relation(StrEnum):
    ABOVE_RANGE = "above_range"  # above the profile's (or default) range
    BELOW_RANGE = "below_range"
    ABOVE = "above"  # above an absolute threshold
    BELOW = "below"


@dataclass(frozen=True, slots=True)
class Check:
    metric: str
    relation: Relation
    threshold: float | None = None


class Adjust(StrEnum):
    SADDLE_UP = "saddle_up"
    SADDLE_DOWN = "saddle_down"
    SADDLE_BACK = "saddle_back"
    SADDLE_FORWARD = "saddle_forward"
    SADDLE_LEVEL = "saddle_level"
    SADDLE_MODEL = "saddle_model"  # width, cut-out
    SHORTER_CRANKS = "shorter_cranks"
    BARS_UP = "bars_up"
    SHORTER_STEM = "shorter_stem"
    HOODS_NEUTRAL_WRIST = "hoods_neutral_wrist"
    CLEAT_ROTATION = "cleat_rotation"  # to the foot's natural angle
    MORE_FLOAT = "more_float"
    CLEAT_BACK = "cleat_back"
    STANCE_WIDTH = "stance_width"
    SHOES = "shoes"  # loosen, wider, metatarsal pad
    SHIM_SHORT_LEG = "shim_short_leg"
    EASIER_GEARS = "easier_gears"  # higher cadence
    LOAD_MANAGEMENT = "load_management"  # back off after a sudden increase
    CHANGE_HAND_POSITION = "change_hand_position"
    STAND_UP_OFTEN = "stand_up_often"
    CORE_ENDURANCE = "core_endurance"


@dataclass(frozen=True, slots=True)
class Move:
    """One adjustment with its usual step (docs §3: one change at a time)."""

    adjust: Adjust
    area: Area
    step: float  # in ``unit``; 0 when not a measured quantity
    unit: str  # "mm", "deg" or ""


MOVES: dict[Adjust, Move] = {
    m.adjust: m
    for m in (
        Move(Adjust.SADDLE_UP, Area.SADDLE, 5.0, "mm"),
        Move(Adjust.SADDLE_DOWN, Area.SADDLE, 5.0, "mm"),
        Move(Adjust.SADDLE_BACK, Area.SADDLE, 5.0, "mm"),
        Move(Adjust.SADDLE_FORWARD, Area.SADDLE, 5.0, "mm"),
        Move(Adjust.SADDLE_LEVEL, Area.SADDLE, 0.0, ""),
        Move(Adjust.SADDLE_MODEL, Area.SADDLE, 0.0, ""),
        Move(Adjust.SHORTER_CRANKS, Area.CRANKS, 2.5, "mm"),
        Move(Adjust.BARS_UP, Area.COCKPIT, 5.0, "mm"),
        Move(Adjust.SHORTER_STEM, Area.COCKPIT, 10.0, "mm"),
        Move(Adjust.HOODS_NEUTRAL_WRIST, Area.COCKPIT, 0.0, ""),
        Move(Adjust.CLEAT_ROTATION, Area.FEET, 2.0, "deg"),
        Move(Adjust.MORE_FLOAT, Area.FEET, 0.0, ""),
        Move(Adjust.CLEAT_BACK, Area.FEET, 3.0, "mm"),
        Move(Adjust.STANCE_WIDTH, Area.FEET, 2.0, "mm"),
        Move(Adjust.SHOES, Area.FEET, 0.0, ""),
        Move(Adjust.SHIM_SHORT_LEG, Area.FEET, 2.0, "mm"),
        Move(Adjust.EASIER_GEARS, Area.RIDING, 0.0, ""),
        Move(Adjust.LOAD_MANAGEMENT, Area.RIDING, 0.0, ""),
        Move(Adjust.CHANGE_HAND_POSITION, Area.RIDING, 0.0, ""),
        Move(Adjust.STAND_UP_OFTEN, Area.RIDING, 0.0, ""),
        Move(Adjust.CORE_ENDURANCE, Area.RIDING, 0.0, ""),
    )
}

OPPOSITES = {
    Adjust.SADDLE_UP: Adjust.SADDLE_DOWN,
    Adjust.SADDLE_DOWN: Adjust.SADDLE_UP,
    Adjust.SADDLE_BACK: Adjust.SADDLE_FORWARD,
    Adjust.SADDLE_FORWARD: Adjust.SADDLE_BACK,
}


@dataclass(frozen=True, slots=True)
class Cause:
    """A fit-related mechanism for a symptom, as the literature describes it."""

    code: str
    adjusts: tuple[Adjust, ...]
    evidence: Evidence
    supports: tuple[Check, ...] = ()  # all hold: the measurement supports the cause
    contradicts: tuple[Check, ...] = ()  # any holds: the measurement argues against it
    needs_view: str | None = None  # "front" or "rear": not checkable from the side
    triggers: frozenset[Trigger] = frozenset()  # make the cause more likely
    changes: frozenset[RecentChange] = frozenset()  # recent changes that point to it


def _c(metric: str, relation: Relation, threshold: float | None = None) -> Check:
    return Check(metric, relation, threshold)


KNEE_HIGH = _c(KNEE_BDC, Relation.ABOVE_RANGE)  # knee too bent at the bottom: saddle low
KNEE_LOW = _c(KNEE_BDC, Relation.BELOW_RANGE)  # knee too straight: saddle high

FEET_CHANGES = frozenset({RecentChange.SHOES, RecentChange.CLEATS, RecentChange.INSOLES})
LOAD = frozenset({Trigger.CLIMBING, Trigger.BIG_GEAR})

# Knowledge base: docs/BIKEFITTING.md §3, one entry per symptom zone.
KNOWLEDGE: dict[Zone, tuple[Cause, ...]] = {
    Zone.KNEE_FRONT: (
        Cause(
            "saddle_low",
            (Adjust.SADDLE_UP,),
            Evidence.CLINICAL,
            supports=(KNEE_HIGH,),
            contradicts=(KNEE_LOW,),
        ),
        Cause(
            "cranks_long",
            (Adjust.SHORTER_CRANKS,),
            Evidence.CLINICAL,
            supports=(_c(KNEE_TDC, Relation.ABOVE, KNEE_TDC_HIGH),),
            changes=frozenset({RecentChange.CRANKS}),
        ),
        Cause("saddle_forward", (Adjust.SADDLE_BACK,), Evidence.PRACTICE, contradicts=(KNEE_LOW,)),
        Cause(
            "gearing",
            (Adjust.EASIER_GEARS,),
            Evidence.CLINICAL,
            triggers=LOAD,
            changes=frozenset({RecentChange.VOLUME}),
        ),
        Cause("knee_tracking_in", (Adjust.CLEAT_ROTATION,), Evidence.STUDY, needs_view="front"),
    ),
    Zone.KNEE_BACK: (
        Cause(
            "saddle_high",
            (Adjust.SADDLE_DOWN,),
            Evidence.CLINICAL,
            supports=(KNEE_LOW,),
            contradicts=(KNEE_HIGH,),
        ),
        Cause(
            "reaching_with_toes",
            (Adjust.SADDLE_DOWN,),
            Evidence.PRACTICE,
            supports=(_c(ANKLE_ROM, Relation.ABOVE, ANKLE_ROM_HIGH),),
            contradicts=(KNEE_HIGH,),
        ),
        Cause("saddle_back", (Adjust.SADDLE_FORWARD,), Evidence.PRACTICE, contradicts=(KNEE_HIGH,)),
    ),
    Zone.KNEE_INNER: (
        Cause(
            "cleat_rotation",
            (Adjust.CLEAT_ROTATION, Adjust.MORE_FLOAT),
            Evidence.PRACTICE,
            needs_view="front",
            changes=FEET_CHANGES,
        ),
        Cause("stance_width", (Adjust.STANCE_WIDTH,), Evidence.PRACTICE, needs_view="front"),
    ),
    Zone.KNEE_OUTER: (
        Cause(
            "saddle_high",
            (Adjust.SADDLE_DOWN,),
            Evidence.CLINICAL,
            supports=(KNEE_LOW,),
            contradicts=(KNEE_HIGH,),
        ),
        Cause(
            "toe_in_cleats",
            (Adjust.CLEAT_ROTATION,),
            Evidence.CLINICAL,
            needs_view="front",
            changes=FEET_CHANGES,
        ),
        Cause("saddle_back", (Adjust.SADDLE_FORWARD,), Evidence.PRACTICE, contradicts=(KNEE_HIGH,)),
        Cause(
            "volume_increase",
            (Adjust.LOAD_MANAGEMENT,),
            Evidence.CLINICAL,
            changes=frozenset({RecentChange.VOLUME}),
        ),
    ),
    Zone.ACHILLES_CALF: (
        Cause(
            "saddle_high",
            (Adjust.SADDLE_DOWN,),
            Evidence.PRACTICE,
            supports=(KNEE_LOW,),
            contradicts=(KNEE_HIGH,),
        ),
        Cause(
            "saddle_low",
            (Adjust.SADDLE_UP,),
            Evidence.CLINICAL,
            supports=(KNEE_HIGH,),
            contradicts=(KNEE_LOW,),
        ),
        Cause(
            "cleat_forward",
            (Adjust.CLEAT_BACK,),
            Evidence.PRACTICE,
            supports=(_c(ANKLE_ROM, Relation.ABOVE, ANKLE_ROM_HIGH),),
            changes=FEET_CHANGES,
        ),
    ),
    Zone.FOREFOOT: (
        Cause("tight_shoes", (Adjust.SHOES,), Evidence.CLINICAL, changes=FEET_CHANGES),
        Cause("cleat_forward", (Adjust.CLEAT_BACK,), Evidence.PRACTICE),
        Cause("mashing", (Adjust.EASIER_GEARS,), Evidence.PRACTICE, triggers=LOAD),
    ),
    Zone.HIP_FRONT: (
        Cause(
            "hip_closed",
            (Adjust.BARS_UP, Adjust.SHORTER_STEM),
            Evidence.CLINICAL,
            supports=(_c(HIP_CLOSED, Relation.BELOW, HIP_CLOSED_LOW),),
            triggers=frozenset({Trigger.DROPS}),
        ),
        Cause(
            "cranks_long",
            (Adjust.SHORTER_CRANKS,),
            Evidence.PRACTICE,
            supports=(_c(KNEE_TDC, Relation.ABOVE, KNEE_TDC_HIGH),),
        ),
    ),
    Zone.HIP_SIDE: (
        Cause(
            "saddle_high",
            (Adjust.SADDLE_DOWN,),
            Evidence.CLINICAL,
            supports=(KNEE_LOW,),
            contradicts=(KNEE_HIGH,),
        ),
        Cause("hip_rocking", (Adjust.SADDLE_DOWN,), Evidence.PRACTICE, needs_view="rear"),
    ),
    Zone.LOW_BACK: (
        Cause(
            "front_end_low_or_long",
            (Adjust.BARS_UP, Adjust.SHORTER_STEM),
            Evidence.STUDY,
            supports=(_c(BACK, Relation.BELOW, BACK_LOW),),
            triggers=frozenset({Trigger.DROPS, Trigger.LONG_RIDES}),
        ),
        Cause(
            "arms_locked",
            (Adjust.SHORTER_STEM,),
            Evidence.PRACTICE,
            supports=(_c(ELBOW, Relation.BELOW, ELBOW_LOCKED),),
        ),
        Cause(
            "saddle_high",
            (Adjust.SADDLE_DOWN,),
            Evidence.PRACTICE,
            supports=(KNEE_LOW,),
            contradicts=(KNEE_HIGH,),
        ),
        Cause(
            "trunk_endurance",
            (Adjust.CORE_ENDURANCE,),
            Evidence.STUDY,
            triggers=frozenset({Trigger.LONG_RIDES}),
        ),
    ),
    Zone.NECK_SHOULDERS: (
        Cause(
            "front_end_low_or_long",
            (Adjust.BARS_UP, Adjust.SHORTER_STEM),
            Evidence.CLINICAL,
            supports=(_c(BACK, Relation.BELOW, BACK_LOW),),
            triggers=frozenset({Trigger.DROPS}),
        ),
        Cause(
            "arms_locked",
            (Adjust.SHORTER_STEM,),
            Evidence.PRACTICE,
            supports=(_c(ELBOW, Relation.BELOW, ELBOW_LOCKED),),
        ),
    ),
    Zone.HANDS: (
        Cause(
            "weight_on_hands",
            (Adjust.SHORTER_STEM, Adjust.BARS_UP),
            Evidence.CLINICAL,
            supports=(_c(ELBOW, Relation.BELOW, ELBOW_LOCKED),),
        ),
        Cause("saddle_nose_down", (Adjust.SADDLE_LEVEL,), Evidence.PRACTICE),
        Cause("wrist_extension", (Adjust.HOODS_NEUTRAL_WRIST,), Evidence.CLINICAL),
        Cause("static_grip", (Adjust.CHANGE_HAND_POSITION,), Evidence.CLINICAL),
    ),
    Zone.SADDLE: (
        Cause(
            "saddle_high",
            (Adjust.SADDLE_DOWN,),
            Evidence.STUDY,
            supports=(KNEE_LOW,),
            contradicts=(KNEE_HIGH,),
        ),
        Cause(
            "bars_below_saddle",
            (Adjust.BARS_UP,),
            Evidence.STUDY,
            supports=(_c(BACK, Relation.BELOW, BACK_LOW),),
        ),
        Cause(
            "saddle_tilt_or_model",
            (Adjust.SADDLE_LEVEL, Adjust.SADDLE_MODEL),
            Evidence.STUDY,
            changes=frozenset({RecentChange.SADDLE}),
        ),
        Cause(
            "sitting_too_long",
            (Adjust.STAND_UP_OFTEN,),
            Evidence.STUDY,
            triggers=frozenset({Trigger.LONG_RIDES}),
        ),
    ),
    Zone.REACHING: (
        Cause(
            "saddle_high",
            (Adjust.SADDLE_DOWN,),
            Evidence.PRACTICE,
            supports=(KNEE_LOW,),
            contradicts=(KNEE_HIGH,),
        ),
        Cause("hip_rocking", (Adjust.SADDLE_DOWN,), Evidence.PRACTICE, needs_view="rear"),
    ),
    Zone.SLIDING: (
        Cause("saddle_nose_down", (Adjust.SADDLE_LEVEL,), Evidence.PRACTICE),
        Cause(
            "reach_long",
            (Adjust.SHORTER_STEM,),
            Evidence.PRACTICE,
            supports=(_c(ELBOW, Relation.BELOW, ELBOW_LOCKED),),
        ),
        Cause(
            "saddle_high",
            (Adjust.SADDLE_DOWN,),
            Evidence.PRACTICE,
            supports=(KNEE_LOW,),
            contradicts=(KNEE_HIGH,),
        ),
    ),
}

# The metrics the knowledge base reads; the interface shows them next to the advice.
INFORMATIVE_METRICS = (KNEE_BDC, KNEE_TDC, HIP_CLOSED, BACK, ELBOW, ANKLE_BDC, ANKLE_ROM)


class Support(StrEnum):
    SUPPORTED = "supported"  # the measurement shows what the cause predicts
    NOT_SUPPORTED = "not_supported"  # measured, and normal
    CONTRADICTED = "contradicted"  # measured, and the opposite
    UNTESTED = "untested"  # not measurable here (another view, the feet, the saddle…)


@dataclass(frozen=True, slots=True)
class Hypothesis:
    symptom: int  # index in the report
    cause: str
    support: Support
    evidence: Evidence
    adjusts: tuple[Adjust, ...]
    likely: bool  # a trigger or recent change points to it
    needs_view: str | None
    measurable: bool  # the side video can check it, when the measurement is reliable


@dataclass(frozen=True, slots=True)
class PlanStep:
    adjust: Adjust
    area: Area
    step: float  # usual step, or the measured change for the saddle height
    unit: str
    because: tuple[str, ...]  # cause codes
    symptoms: tuple[int, ...]
    measured: bool  # backed by the measurement, not only by the symptom
    likely: bool  # the rider's answers (triggers, recent changes) point to it
    now: bool  # the one change to make first


@dataclass(frozen=True, slots=True)
class Measurement:
    """What one filmed side measured: medians, whether its quality allows advice, and the
    saddle-height change the analysis computed (mm, None when the scale is unknown)."""

    metrics: Mapping[str, float]
    reliable: bool
    saddle_change_mm: float | None = None


@dataclass(frozen=True, slots=True)
class FitAdvice:
    referral: bool  # red flag: no position advice
    consult: bool  # long-standing or strong: see a professional alongside
    hypotheses: tuple[Hypothesis, ...]
    plan: tuple[PlanStep, ...]
    measured: bool  # at least one reliable measurement checked the causes
    missing_views: tuple[str, ...]  # views that would check more causes


def _target(metric: str, profile: Profile) -> Range | None:
    r = profile.ranges.get(metric)
    if r is not None:
        return r.range
    return KNEE_BDC_RANGE if metric == KNEE_BDC else None


def holds(check: Check, metrics: Mapping[str, float], profile: Profile) -> bool | None:
    """True or False when measured; None when the metric is missing."""
    value = metrics.get(check.metric)
    if value is None or math.isnan(value):
        return None
    if check.relation in (Relation.ABOVE_RANGE, Relation.BELOW_RANGE):
        target = _target(check.metric, profile)
        if target is None:
            return None
        return value > target.high if check.relation is Relation.ABOVE_RANGE else value < target.low
    if check.threshold is None:
        return None
    return value > check.threshold if check.relation is Relation.ABOVE else value < check.threshold


def assess(cause: Cause, metrics: Mapping[str, float], profile: Profile) -> Support:
    if any(holds(c, metrics, profile) for c in cause.contradicts):
        return Support.CONTRADICTED
    if not cause.supports:
        return Support.UNTESTED
    results = [holds(c, metrics, profile) for c in cause.supports]
    if any(r is None for r in results):
        return Support.UNTESTED
    return Support.SUPPORTED if all(results) else Support.NOT_SUPPORTED


def _likely(cause: Cause, symptom: Symptom, report: SymptomReport) -> bool:
    return bool(cause.triggers & symptom.triggers) or bool(cause.changes & report.recent_changes)


def measurement_for(
    symptom: Symptom, measurements: Mapping[str, Measurement]
) -> Measurement | None:
    """The filmed side of the painful leg; else the reliable sides averaged."""
    if symptom.side in (BodySide.LEFT, BodySide.RIGHT):
        own = measurements.get(symptom.side.value)
        if own is not None and own.reliable:
            return own
    usable = [m for m in measurements.values() if m.reliable]
    if not usable:
        return None
    if len(usable) == 1:
        return usable[0]
    names: set[str] = set(usable[0].metrics).intersection(*(m.metrics for m in usable[1:]))
    metrics = {n: sum(m.metrics[n] for m in usable) / len(usable) for n in names}
    changes = [m.saddle_change_mm for m in usable if m.saddle_change_mm is not None]
    change = sum(changes) / len(changes) if changes else None
    return Measurement(metrics, True, change)


def advise(
    report: SymptomReport,
    profile: Profile,
    measurements: Mapping[str, Measurement],
    views: frozenset[str] = frozenset(),
) -> FitAdvice:
    """``measurements``: by filmed side ("left", "right"); ``views``: every view filmed in the
    session ("left", "right", "front", "rear")."""
    consult = report.no_improvement_after_changes or any(
        s.intensity >= STRONG_PAIN or (s.weeks or 0) > LONG_STANDING_WEEKS for s in report.symptoms
    )
    measured = any(m.reliable for m in measurements.values())
    if report.red_flags:
        return FitAdvice(True, True, (), (), measured, ())

    hypotheses: list[Hypothesis] = []
    saddle_changes: list[float] = []
    for i, symptom in enumerate(report.symptoms):
        m = measurement_for(symptom, measurements)
        if m is not None and m.saddle_change_mm is not None:
            saddle_changes.append(m.saddle_change_mm)
        for cause in KNOWLEDGE[symptom.zone]:
            support = assess(cause, m.metrics if m else {}, profile)
            if cause.needs_view is not None and cause.needs_view in views:
                support = Support.UNTESTED  # filmed, but not analysed yet (#24, #40)
            hypotheses.append(
                Hypothesis(
                    symptom=i,
                    cause=cause.code,
                    support=support,
                    evidence=cause.evidence,
                    adjusts=cause.adjusts,
                    likely=_likely(cause, symptom, report),
                    needs_view=cause.needs_view,
                    measurable=bool(cause.supports or cause.contradicts),
                )
            )
    saddle_change = saddle_changes[0] if saddle_changes else None
    plan = _plan(hypotheses, report, profile, saddle_change)
    missing = sorted({h.needs_view for h in hypotheses if h.needs_view} - views)
    return FitAdvice(False, consult, tuple(hypotheses), plan, measured, tuple(missing))


def _plan(
    hypotheses: list[Hypothesis],
    report: SymptomReport,
    profile: Profile,
    saddle_change_mm: float | None,
) -> tuple[PlanStep, ...]:
    """Adjustments of the plausible causes, one change at a time, in the approach's order."""
    order = profile.approach.order if profile.approach else DEFAULT_ORDER
    plausible = [
        h
        for h in hypotheses
        if h.support is Support.SUPPORTED
        or (h.support is Support.UNTESTED and (h.likely or not h.measurable))
    ]
    measured_adjusts = {a for h in plausible if h.support is Support.SUPPORTED for a in h.adjusts}
    steps: dict[Adjust, PlanStep] = {}
    for h in plausible:
        for adjust in h.adjusts:
            opposite = OPPOSITES.get(adjust)
            if opposite in measured_adjusts and adjust not in measured_adjusts:
                continue  # the measurement says the other way (docs §3: measurement first)
            move = MOVES[adjust]
            prev = steps.get(adjust)
            steps[adjust] = PlanStep(
                adjust=adjust,
                area=move.area,
                step=_step(adjust, move, saddle_change_mm),
                unit=move.unit,
                because=(*(prev.because if prev else ()), h.cause),
                symptoms=tuple(sorted({*(prev.symptoms if prev else ()), h.symptom})),
                measured=(prev.measured if prev else False) or h.support is Support.SUPPORTED,
                likely=(prev.likely if prev else False) or h.likely,
                now=False,
            )
    # Two opposite saddle moves, neither measured: the direction must come from a recording.
    for adjust, opposite in OPPOSITES.items():
        if adjust in steps and opposite in steps:
            steps.pop(adjust, None)
            steps.pop(opposite, None)

    def rank(s: PlanStep) -> tuple[int, int, int, int, int]:
        """Measured first, then what the answers point to, then the approach's order."""
        area = order.index(s.area) if s.area in order else len(order)
        weight = max((report.symptoms[i].intensity for i in s.symptoms), default=0)
        return (0 if s.measured else 1, 0 if s.likely else 1, area, -len(s.symptoms), -weight)

    ordered = sorted(steps.values(), key=rank)
    return tuple(replace(s, now=i == 0) for i, s in enumerate(ordered))


def _step(adjust: Adjust, move: Move, saddle_change_mm: float | None) -> float:
    """The measured saddle change when there is one, capped per session; else the usual step."""
    measured = adjust in (Adjust.SADDLE_UP, Adjust.SADDLE_DOWN) and saddle_change_mm
    if measured and saddle_change_mm is not None:
        return min(abs(saddle_change_mm), SADDLE_STEP_MAX_MM)
    return move.step
