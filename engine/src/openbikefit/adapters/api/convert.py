"""Conversions between application results and the API's schemas.

Shared by the REST API and the MCP server, so both describe a session the same way.
"""

from __future__ import annotations

from collections.abc import Mapping

from openbikefit.adapters.api import schemas as s
from openbikefit.application.serialization import difference_to_dict, num
from openbikefit.application.use_cases.bikes import BikeAnalysis, BikeHistory, Comparison
from openbikefit.application.use_cases.fit_advice import SessionAdvice
from openbikefit.application.use_cases.sessions import (
    CaptureAngles,
    CaptureDetail,
    SessionDetail,
)
from openbikefit.domain.comparison import Difference
from openbikefit.domain.entities import Bike, Session
from openbikefit.domain.fit import Profile
from openbikefit.domain.skeleton import Side
from openbikefit.domain.symptoms import Symptom, SymptomReport


def session_out(x: Session) -> s.SessionSummary:
    return s.SessionSummary(
        id=x.id,
        created_at=x.created_at,
        title=x.title,
        note=x.note,
        bike_id=x.bike_id,
        settings=x.settings,
    )


def capture_out(c: CaptureDetail, filmed_side: Side | None = None) -> s.CaptureOut:
    cam = c.capture.camera
    result = c.latest_result
    return s.CaptureOut(
        id=c.capture.id,
        view=c.capture.view.value,
        created_at=c.capture.created_at,
        camera=s.CameraOut(
            device=cam.device,
            width=cam.width,
            height=cam.height,
            fps=cam.fps,
            mm_per_px=cam.scale.mm_per_px if cam.scale else None,
        ),
        has_video=c.has_video,
        has_playback=c.has_playback,
        track_id=c.tracks[-1].id if c.tracks else None,
        analysis=s.AnalysisOut.model_validate(result) if result else None,
        provenance=provenance_out(c),
        filmed_side=filmed_side,
    )


def provenance_out(c: CaptureDetail) -> s.ProvenanceOut | None:
    analysis, track = c.latest_analysis, c.latest_track
    if analysis is None or track is None:
        return None
    return s.ProvenanceOut(
        model_id=track.key.model_id,
        model_sha256=track.key.model_sha256,
        provider=track.key.provider,
        precision=track.key.precision,
        crop=track.key.crop,
        profile_id=analysis.profile_id,
        algorithm_version=analysis.algorithm_version,
        analysed_at=analysis.created_at,
    )


def bike_ref(b: Bike | None) -> s.BikeRefOut | None:
    return s.BikeRefOut(id=b.id, name=b.name) if b else None


def list_item(d: SessionDetail) -> s.SessionListItem:
    headline = d.headline()
    quality = s.QualityOut.model_validate(headline["quality"]) if headline else None
    knee = headline["metrics"].get("knee_bdc_flexion") if headline else None
    return s.SessionListItem(
        session=session_out(d.session),
        bike=bike_ref(d.bike),
        views=sorted({c.capture.view.value for c in d.captures}),
        side=headline["side"] if headline else None,
        quality_score=quality.score if quality else None,
        quality_level=quality.level if quality else None,
        can_recommend=quality.can_recommend if quality else False,
        knee_bdc_flexion=knee["median"] if knee else None,
    )


def angles_out(a: CaptureAngles) -> s.AnglesOut:
    series = a.series
    return s.AnglesOut(
        side=series.side,
        ts=[float(t) for t in series.ts],
        knee_flexion=[num(180.0 - float(v)) for v in series.knee],
        hip_angle=[num(float(v)) for v in series.hip],
        back_angle=[num(float(v)) for v in series.back],
        bdc_indices=list(a.bdc_indices),
    )


def difference_out(d: Difference) -> s.DifferenceOut:
    return s.DifferenceOut.model_validate(difference_to_dict(d))


def bike_out(b: Bike) -> s.BikeOut:
    return s.BikeOut(id=b.id, name=b.name, created_at=b.created_at)


def comparison_out(c: Comparison | None) -> s.ComparisonOut | None:
    if c is None:
        return None
    return s.ComparisonOut(
        previous=session_out(c.previous),
        adjustment=c.adjustment,
        changes=[difference_out(x) for x in c.changes],
    )


def profile_out(p: Profile) -> s.ProfileOut:
    a = p.approach
    return s.ProfileOut(
        id=p.id,
        name=p.name,
        description=p.description,
        ranges={
            k: s.RangeOut(
                low=r.range.low,
                high=r.range.high,
                unit=r.unit,
                sources=list(r.sources),
                note=r.note,
            )
            for k, r in p.ranges.items()
        },
        approach=None
        if a is None
        else s.ApproachOut(
            school=a.school,
            philosophy=a.philosophy,
            evidence=a.evidence,
            basis=a.basis,
            static_offset_deg=a.static_offset_deg,
            order=list(a.order),
            needs=list(a.needs),
        ),
    )


def report_in(r: s.SymptomReportIO) -> SymptomReport:
    return SymptomReport(
        symptoms=tuple(
            Symptom(
                zone=x.zone,
                side=x.side,
                kind=x.kind,
                intensity=x.intensity,
                onset_minutes=x.onset_minutes,
                triggers=frozenset(x.triggers),
                phase=x.phase,
                weeks=x.weeks,
            )
            for x in r.symptoms
        ),
        red_flags=frozenset(r.red_flags),
        recent_changes=frozenset(r.recent_changes),
        no_improvement_after_changes=r.no_improvement_after_changes,
        note=r.note,
    )


def report_out(r: SymptomReport) -> s.SymptomReportIO:
    return s.SymptomReportIO(
        symptoms=[
            s.SymptomIO(
                zone=x.zone,
                side=x.side,
                kind=x.kind,
                intensity=x.intensity,
                onset_minutes=x.onset_minutes,
                triggers=sorted(x.triggers),
                phase=x.phase,
                weeks=x.weeks,
            )
            for x in r.symptoms
        ],
        red_flags=sorted(r.red_flags),
        recent_changes=sorted(r.recent_changes),
        no_improvement_after_changes=r.no_improvement_after_changes,
        note=r.note,
    )


def advice_out(session_id: str, a: SessionAdvice) -> s.AdviceOut:
    adv = a.advice
    return s.AdviceOut(
        session_id=session_id,
        profile_id=a.profile.id,
        referral=adv.referral,
        consult=adv.consult,
        measured=adv.measured,
        missing_views=list(adv.missing_views),
        report=report_out(a.report),
        measurements={
            side: s.MeasurementOut(
                reliable=m.reliable,
                metrics={k: v for k, v in m.metrics.items() if num(v) is not None},
                saddle_change_mm=num(m.saddle_change_mm),
            )
            for side, m in a.measurements.items()
        },
        hypotheses=[
            s.HypothesisOut(
                symptom=h.symptom,
                cause=h.cause,
                support=h.support,
                evidence=h.evidence,
                adjusts=list(h.adjusts),
                likely=h.likely,
                needs_view=h.needs_view,
            )
            for h in adv.hypotheses
        ],
        plan=[
            s.PlanStepOut(
                adjust=p.adjust,
                area=p.area,
                step=p.step,
                unit=p.unit,
                because=list(p.because),
                symptoms=list(p.symptoms),
                measured=p.measured,
                likely=p.likely,
                now=p.now,
            )
            for p in adv.plan
        ],
    )


def detail_out(
    d: SessionDetail,
    comparison: Comparison | None = None,
    filmed_sides: Mapping[str, Side] | None = None,
) -> s.SessionDetailOut:
    filmed = filmed_sides or {}
    return s.SessionDetailOut(
        session=session_out(d.session),
        captures=[capture_out(c, filmed.get(c.capture.id)) for c in d.captures],
        bike=bike_ref(d.bike),
        comparison=comparison_out(comparison),
        asymmetry=[difference_out(x) for x in d.asymmetry],
    )


def bike_analysis_out(a: BikeAnalysis) -> s.BikeAnalysisOut:
    item = list_item(a.detail)
    return s.BikeAnalysisOut(**dict(item), comparison=comparison_out(a.comparison))


def bike_history_out(h: BikeHistory) -> s.BikeHistoryOut:
    return s.BikeHistoryOut(
        bike=bike_out(h.bike), analyses=[bike_analysis_out(a) for a in h.analyses]
    )
