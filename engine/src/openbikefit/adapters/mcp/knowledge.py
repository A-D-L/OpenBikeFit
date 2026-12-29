"""The fitting knowledge base as plain data, for an agent to read and cite.

Built from the same tables the engine reasons with (domain.advice), so what the agent reads is
what the advice applies: no second copy to keep in step.
"""

from __future__ import annotations

from typing import Any

from openbikefit.domain import advice as a
from openbikefit.domain import analysis as measures
from openbikefit.domain.fit import DEFAULT_ORDER, Evidence

EVIDENCE_MEANING = {
    Evidence.STUDY.value: "study or systematic review with data on this link",
    Evidence.CLINICAL.value: "clinical review or published expert consensus",
    Evidence.PRACTICE.value: "practitioner lore (fitters, physiotherapists): the weakest",
}

SUPPORT_MEANING = {
    a.Support.SUPPORTED.value: "the measurement shows what the cause predicts",
    a.Support.NOT_SUPPORTED.value: "measured, and normal: look elsewhere first",
    a.Support.CONTRADICTED.value: "measured, and the opposite: do not make this change",
    a.Support.UNTESTED.value: "the side video cannot check it (another view, the feet...)",
}


# No range on purpose: the published ones are vendor data, narrower than our keypoint offset.
MEASURES_WITHOUT_TARGET = {
    measures.SHOULDER: "hip-shoulder-wrist angle, how far the arms reach. Changes with the hand "
    "position (tops, hoods, drops) and with the back angle: compare like with like.",
    measures.ANKLE_MIN: "smallest angle between the shin and the sole during the stroke (heel "
    "lowest). Not the same definition as ankle_bdc_angle: never compare the two.",
    measures.ANKLE_MAX: "largest angle between the shin and the sole during the stroke (toes "
    "lowest).",
    measures.HIP_OPEN: "most open torso-thigh angle of the stroke; follows the back angle.",
    measures.HIP_ROM: "most open minus most closed hip angle.",
    measures.HIP_TRAVEL: "up-and-down movement of the hip point per stroke, in mm (or % of the "
    "thigh without a scale). Mostly skin and thigh movement: it does not show pelvic rocking, "
    "which needs a rear view, nor a saddle that is too high.",
}


def _check(c: a.Check) -> dict[str, Any]:
    return {"metric": c.metric, "relation": c.relation.value, "threshold": c.threshold}


def _cause(c: a.Cause) -> dict[str, Any]:
    return {
        "cause": c.code,
        "adjusts": [x.value for x in c.adjusts],
        "evidence": c.evidence.value,
        "supported_when_all": [_check(x) for x in c.supports],
        "contradicted_when_any": [_check(x) for x in c.contradicts],
        "needs_view": c.needs_view,
        "more_likely_with_triggers": sorted(t.value for t in c.triggers),
        "more_likely_after_changes": sorted(x.value for x in c.changes),
    }


def rules() -> dict[str, Any]:
    """Symptom zones and their causes, the usual steps and the thresholds the advice uses."""
    return {
        "principles": [
            "The measurement decides the direction; the symptom only chooses which causes to "
            "check.",
            "A cause the measurement contradicts is never advised.",
            "One change at a time, in small steps, then ride 1-2 weeks and measure again.",
            f"At most {a.SADDLE_STEP_MAX_MM:g} mm of saddle height per session.",
            "A red flag means: no position advice, see a health professional.",
            "Advice from symptoms is a hypothesis to test, never a diagnosis.",
        ],
        "evidence_levels": EVIDENCE_MEANING,
        "support_levels": SUPPORT_MEANING,
        "thresholds": {
            "knee_bdc_flexion_default_range_deg": [a.KNEE_BDC_RANGE.low, a.KNEE_BDC_RANGE.high],
            "knee_tdc_flexion_high_deg": a.KNEE_TDC_HIGH,
            "hip_closed_low_deg": a.HIP_CLOSED_LOW,
            "elbow_locked_deg": a.ELBOW_LOCKED,
            "back_low_deg": a.BACK_LOW,
            "ankle_range_of_motion_high_deg": a.ANKLE_ROM_HIGH,
        },
        "measures_without_target": {
            "how_to_use": "Before / after with the same camera and hand position only. Never call "
            "a value good or bad, and never decide an adjustment from it.",
            "measures": MEASURES_WITHOUT_TARGET,
        },
        "default_area_order": [x.value for x in DEFAULT_ORDER],
        "moves": {
            m.adjust.value: {"area": m.area.value, "usual_step": m.step, "unit": m.unit}
            for m in a.MOVES.values()
        },
        "zones": {zone.value: [_cause(c) for c in causes] for zone, causes in a.KNOWLEDGE.items()},
    }
