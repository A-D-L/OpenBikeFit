"""Conversions between application results and the API's schemas.

Shared by the REST API and the MCP server, so both describe a session the same way.
"""

from __future__ import annotations

from openbikefit.adapters.api import schemas as s
from openbikefit.application.serialization import difference_to_dict, num
from openbikefit.application.use_cases.bikes import BikeDetail, PositionHistory
from openbikefit.application.use_cases.fit_advice import SessionAdvice
from openbikefit.application.use_cases.sessions import (
    CaptureAngles,
    CaptureDetail,
    SessionContext,
    SessionDetail,
)
from openbikefit.domain.comparison import Difference
from openbikefit.domain.entities import Position, PositionRevision, Session
from openbikefit.domain.fit import Profile
from openbikefit.domain.symptoms import Symptom, SymptomReport


def session_out(x: Session) -> s.SessionSummary:
    return s.SessionSummary(
        id=x.id, created_at=x.created_at, note=x.note, revision_id=x.revision_id
    )


def capture_out(c: CaptureDetail) -> s.CaptureOut:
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
        profile_id=analysis.profile_id,
        algorithm_version=analysis.algorithm_version,
        analysed_at=analysis.created_at,
    )


def context_out(c: SessionContext | None) -> s.SessionContextOut | None:
    if c is None:
        return None
    return s.SessionContextOut(
        bike_id=c.bike.id,
        bike_name=c.bike.name,
        position_id=c.position.id,
        position_name=c.position.name,
        position_kind=c.position.kind.value,
    )


def list_item(d: SessionDetail) -> s.SessionListItem:
    sides = d.latest_by_side()
    headline = sides.get("left") or sides.get("right")
    quality = s.QualityOut.model_validate(headline["quality"]) if headline else None
    knee = headline["metrics"].get("knee_bdc_flexion") if headline else None
    return s.SessionListItem(
        session=session_out(d.session),
        context=context_out(d.context),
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


def revision_out(r: PositionRevision) -> s.RevisionOut:
    return s.RevisionOut(
        id=r.id,
        position_id=r.position_id,
        created_at=r.created_at,
        settings=r.settings,
        note=r.note,
    )


def position_out(p: Position) -> s.PositionOut:
    return s.PositionOut(id=p.id, bike_id=p.bike_id, name=p.name, kind=p.kind.value)


def bike_out(b: BikeDetail) -> s.BikeOut:
    return s.BikeOut(
        id=b.bike.id,
        name=b.bike.name,
        created_at=b.bike.created_at,
        positions=[position_out(p) for p in b.positions],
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


def detail_out(d: SessionDetail) -> s.SessionDetailOut:
    return s.SessionDetailOut(
        session=session_out(d.session),
        captures=[capture_out(c) for c in d.captures],
        revision=revision_out(d.revision) if d.revision else None,
        context=context_out(d.context),
        asymmetry=[difference_out(x) for x in d.asymmetry],
    )


def history_out(h: PositionHistory) -> s.PositionHistoryOut:
    return s.PositionHistoryOut(
        bike=bike_out(BikeDetail(h.bike, (h.position,))),
        position=position_out(h.position),
        entries=[
            s.HistoryEntryOut(
                revision=revision_out(e.revision),
                adjustment=e.adjustment,
                sessions=[
                    s.MeasuredSessionOut(
                        session=session_out(m.session),
                        analysis=s.AnalysisOut.model_validate(m.result) if m.result else None,
                    )
                    for m in e.sessions
                ],
                changes=[difference_out(x) for x in e.changes],
            )
            for e in h.entries
        ],
    )
