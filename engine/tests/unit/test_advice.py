"""Symptoms combined with measurements (docs/BIKEFITTING.md §3-§5)."""

from __future__ import annotations

import pytest
from openbikefit.domain.advice import (
    KNOWLEDGE,
    MOVES,
    Adjust,
    FitAdvice,
    Hypothesis,
    Measurement,
    Support,
    advise,
)
from openbikefit.domain.analysis import BACK, ELBOW, HIP_CLOSED, KNEE_BDC, KNEE_TDC
from openbikefit.domain.fit import Approach, Area, Evidence, MetricRange, Profile, Range
from openbikefit.domain.symptoms import (
    BodySide,
    RecentChange,
    RedFlag,
    Symptom,
    SymptomReport,
    Trigger,
    Zone,
)

PROFILE = Profile(
    "p",
    "P",
    "",
    {KNEE_BDC: MetricRange(KNEE_BDC, Range(33, 43), "deg", ())},
)
NORMAL = {KNEE_BDC: 38.0, KNEE_TDC: 110.0, HIP_CLOSED: 55.0, BACK: 45.0, ELBOW: 20.0}


def side(**metrics: float) -> dict[str, Measurement]:
    return {"left": Measurement({**NORMAL, **metrics}, reliable=True, saddle_change_mm=None)}


def report(
    *symptoms: Symptom,
    red_flags: frozenset[RedFlag] = frozenset(),
    recent_changes: frozenset[RecentChange] = frozenset(),
) -> SymptomReport:
    return SymptomReport(symptoms, red_flags, recent_changes)


def support_of(hypotheses: tuple[Hypothesis, ...], cause: str) -> Support:
    return next(h.support for h in hypotheses if h.cause == cause)


def adjusts(advice: FitAdvice) -> list[Adjust]:
    return [s.adjust for s in advice.plan]


def test_every_zone_has_causes_with_known_moves() -> None:
    assert set(KNOWLEDGE) == set(Zone)
    for causes in KNOWLEDGE.values():
        assert causes
        for c in causes:
            assert all(a in MOVES for a in c.adjusts)


def test_red_flag_gives_no_position_advice() -> None:
    a = advise(
        report(Symptom(Zone.KNEE_FRONT), red_flags=frozenset({RedFlag.SWELLING_OR_LOCKING})),
        PROFILE,
        side(**{KNEE_BDC: 50.0}),
    )
    assert a.referral
    assert a.consult
    assert a.plan == ()
    assert a.hypotheses == ()


def test_anterior_knee_with_low_saddle_raises_it_first() -> None:
    a = advise(report(Symptom(Zone.KNEE_FRONT, intensity=5)), PROFILE, side(**{KNEE_BDC: 48.0}))
    assert support_of(a.hypotheses, "saddle_low") is Support.SUPPORTED
    assert a.plan[0].adjust is Adjust.SADDLE_UP
    assert a.plan[0].now
    assert a.plan[0].measured
    assert sum(s.now for s in a.plan) == 1


def test_measurement_decides_direction_not_the_symptom() -> None:
    """Anterior knee pain but the knee is already straight: never 'raise the saddle'."""
    a = advise(report(Symptom(Zone.KNEE_FRONT)), PROFILE, side(**{KNEE_BDC: 28.0}))
    assert support_of(a.hypotheses, "saddle_low") is Support.CONTRADICTED
    assert Adjust.SADDLE_UP not in adjusts(a)
    assert Adjust.SADDLE_BACK not in adjusts(a)  # saddle_forward contradicted too


def test_posterior_knee_with_high_saddle_lowers_it() -> None:
    a = advise(report(Symptom(Zone.KNEE_BACK)), PROFILE, side(**{KNEE_BDC: 28.0}))
    assert a.plan[0].adjust is Adjust.SADDLE_DOWN


def test_saddle_change_uses_the_measured_mm_capped_per_session() -> None:
    m = {"left": Measurement({**NORMAL, KNEE_BDC: 28.0}, True, saddle_change_mm=-14.0)}
    a = advise(report(Symptom(Zone.KNEE_BACK)), PROFILE, m)
    assert a.plan[0].adjust is Adjust.SADDLE_DOWN
    assert a.plan[0].step == pytest.approx(10.0)


def test_unreliable_measurement_checks_nothing() -> None:
    m = {"left": Measurement({**NORMAL, KNEE_BDC: 48.0}, reliable=False)}
    a = advise(report(Symptom(Zone.KNEE_FRONT)), PROFILE, m)
    assert not a.measured
    assert support_of(a.hypotheses, "saddle_low") is Support.UNTESTED
    assert Adjust.SADDLE_UP not in adjusts(a)  # no direction without a measurement


def test_in_range_knee_points_to_other_causes() -> None:
    a = advise(
        report(Symptom(Zone.KNEE_FRONT, triggers=frozenset({Trigger.BIG_GEAR}))),
        PROFILE,
        side(),
    )
    assert support_of(a.hypotheses, "saddle_low") is Support.NOT_SUPPORTED
    assert Adjust.EASIER_GEARS in adjusts(a)
    assert Adjust.CLEAT_ROTATION in adjusts(a)  # needs the front view: kept, not checkable
    assert "front" in a.missing_views


def test_answers_rank_a_cause_before_symptom_only_ones() -> None:
    """Pain when climbing points to gearing: before the cleat rotation the front view needs."""
    a = advise(
        report(Symptom(Zone.KNEE_FRONT, triggers=frozenset({Trigger.CLIMBING}))),
        PROFILE,
        side(),
    )
    assert a.plan[0].adjust is Adjust.EASIER_GEARS
    assert a.plan[0].now
    assert a.plan[0].likely


def test_measured_step_still_comes_before_the_answers() -> None:
    a = advise(
        report(Symptom(Zone.KNEE_FRONT, triggers=frozenset({Trigger.CLIMBING}))),
        PROFILE,
        side(**{KNEE_BDC: 48.0}),
    )
    assert a.plan[0].adjust is Adjust.SADDLE_UP


def test_low_back_with_low_front_end() -> None:
    a = advise(report(Symptom(Zone.LOW_BACK)), PROFILE, side(**{BACK: 28.0}))
    assert support_of(a.hypotheses, "front_end_low_or_long") is Support.SUPPORTED
    assert a.plan[0].area is Area.COCKPIT


def test_shared_adjustment_counts_symptoms_once_each() -> None:
    a = advise(
        report(Symptom(Zone.LOW_BACK), Symptom(Zone.NECK_SHOULDERS)),
        PROFILE,
        side(**{BACK: 28.0}),
    )
    bars = next(s for s in a.plan if s.adjust is Adjust.BARS_UP)
    assert bars.symptoms == (0, 1)


def test_recent_change_makes_an_untestable_cause_likely() -> None:
    a = advise(
        report(Symptom(Zone.ACHILLES_CALF), recent_changes=frozenset({RecentChange.CLEATS})),
        PROFILE,
        side(),
    )
    cleat = next(h for h in a.hypotheses if h.cause == "cleat_forward")
    assert cleat.likely


def test_approach_order_breaks_ties_between_areas() -> None:
    feet_first = Profile(
        "hogg",
        "H",
        "",
        PROFILE.ranges,
        Approach("hogg", "", Evidence.PRACTICE, order=(Area.FEET, Area.SADDLE, Area.COCKPIT)),
    )
    symptoms = report(Symptom(Zone.FOREFOOT), Symptom(Zone.HANDS))
    default = advise(symptoms, PROFILE, side())
    hogg = advise(symptoms, feet_first, side())
    assert default.plan[0].area is Area.SADDLE  # level the saddle (hands)
    assert hogg.plan[0].area is Area.FEET


def test_painful_side_uses_its_own_measurement() -> None:
    m = {
        "left": Measurement({**NORMAL, KNEE_BDC: 38.0}, True),
        "right": Measurement({**NORMAL, KNEE_BDC: 28.0}, True),
    }
    left = advise(report(Symptom(Zone.KNEE_BACK, side=BodySide.LEFT)), PROFILE, m)
    right = advise(report(Symptom(Zone.KNEE_BACK, side=BodySide.RIGHT)), PROFILE, m)
    assert support_of(left.hypotheses, "saddle_high") is Support.NOT_SUPPORTED
    assert support_of(right.hypotheses, "saddle_high") is Support.SUPPORTED


def test_strong_or_long_standing_pain_suggests_a_professional() -> None:
    assert advise(report(Symptom(Zone.HANDS, intensity=8)), PROFILE, side()).consult
    assert advise(report(Symptom(Zone.HANDS, weeks=10)), PROFILE, side()).consult
    assert not advise(report(Symptom(Zone.HANDS, intensity=3)), PROFILE, side()).consult


def test_intensity_is_bounded() -> None:
    with pytest.raises(ValueError, match="intensity"):
        Symptom(Zone.HANDS, intensity=11)
