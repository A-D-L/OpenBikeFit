"""What the rider feels: the symptom questionnaire (docs/BIKEFITTING.md §3-§5).

Pure values, no advice here: see :mod:`openbikefit.domain.advice`.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

MAX_INTENSITY = 10
LONG_STANDING_WEEKS = 6  # past this, a health professional should be seen (docs §4)
STRONG_PAIN = 7  # 0-10 scale


class Zone(StrEnum):
    KNEE_FRONT = "knee_front"
    KNEE_BACK = "knee_back"
    KNEE_INNER = "knee_inner"
    KNEE_OUTER = "knee_outer"
    ACHILLES_CALF = "achilles_calf"
    FOREFOOT = "forefoot"  # ball of the foot, toes: numbness, "hot foot"
    HIP_FRONT = "hip_front"  # hip flexors, groin
    HIP_SIDE = "hip_side"
    LOW_BACK = "low_back"
    NECK_SHOULDERS = "neck_shoulders"
    HANDS = "hands"  # numbness, tingling, wrist pain
    SADDLE = "saddle"  # sit bones, perineum, saddle sores
    REACHING = "reaching"  # "I reach for the pedals", hips rocking
    SLIDING = "sliding"  # sliding forward on the saddle


class BodySide(StrEnum):
    LEFT = "left"
    RIGHT = "right"
    BOTH = "both"
    CENTRAL = "central"


class SymptomKind(StrEnum):
    PAIN = "pain"
    NUMBNESS = "numbness"  # numbness, tingling, burning
    DISCOMFORT = "discomfort"  # ache, fatigue, feeling of reaching
    SKIN = "skin"  # irritation, saddle sores


class Trigger(StrEnum):
    CLIMBING = "climbing"  # seated, high torque
    BIG_GEAR = "big_gear"  # low cadence
    SPRINTING = "sprinting"
    DROPS = "drops"  # in the drops or on the aero bars
    LONG_RIDES = "long_rides"
    HIGH_CADENCE = "high_cadence"


class StrokePhase(StrEnum):
    TOP = "top"
    DOWNSTROKE = "downstroke"
    BOTTOM = "bottom"
    UPSTROKE = "upstroke"
    UNKNOWN = "unknown"


class RedFlag(StrEnum):
    """Any of these: no position advice for that rider, see a health professional (docs §4)."""

    TRAUMA = "trauma"
    SWELLING_OR_LOCKING = "swelling_or_locking"
    REST_OR_NIGHT_PAIN = "rest_or_night_pain"
    INFECTION_SIGNS = "infection_signs"
    PERSISTENT_NUMBNESS = "persistent_numbness"
    WEAKNESS = "weakness"
    GENITAL_OR_BLADDER = "genital_or_bladder"
    BACK_WITH_LEG_SYMPTOMS = "back_with_leg_symptoms"
    CALF_SWELLING = "calf_swelling"
    CHEST_OR_FAINTNESS = "chest_or_faintness"
    COLD_OR_DISCOLOURED = "cold_or_discoloured"
    LUMP_BEHIND_KNEE = "lump_behind_knee"
    YOUNG_RIDER_JOINT_PAIN = "young_rider_joint_pain"


class RecentChange(StrEnum):
    BIKE = "bike"
    SADDLE = "saddle"
    SHOES = "shoes"
    CLEATS = "cleats"
    INSOLES = "insoles"
    CRANKS = "cranks"
    POSITION = "position"
    VOLUME = "volume"  # sudden increase in riding


@dataclass(frozen=True, slots=True)
class Symptom:
    zone: Zone
    side: BodySide = BodySide.BOTH
    kind: SymptomKind = SymptomKind.PAIN
    intensity: int = 3  # 0-10 while riding
    onset_minutes: int | None = None  # None: from the start / not known
    triggers: frozenset[Trigger] = frozenset()
    phase: StrokePhase = StrokePhase.UNKNOWN
    weeks: float | None = None  # how long the problem has lasted

    def __post_init__(self) -> None:
        if not 0 <= self.intensity <= MAX_INTENSITY:
            raise ValueError(f"intensity must be 0-{MAX_INTENSITY}, got {self.intensity}")


@dataclass(frozen=True, slots=True)
class SymptomReport:
    symptoms: tuple[Symptom, ...] = ()
    red_flags: frozenset[RedFlag] = frozenset()
    recent_changes: frozenset[RecentChange] = frozenset()
    no_improvement_after_changes: bool = False  # two position changes already tried
    note: str = ""
