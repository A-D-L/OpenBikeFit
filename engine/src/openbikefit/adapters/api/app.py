"""FastAPI application: REST routes, the event WebSocket and the binary preview WebSocket."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import segno
from fastapi import Depends, FastAPI, Header, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from openbikefit.adapters.api import schemas as s
from openbikefit.adapters.api.hub import Hub
from openbikefit.adapters.api.jobs import Job, JobManager
from openbikefit.adapters.api.models import ModelInstaller
from openbikefit.adapters.api.security import (
    ALLOWED_ORIGINS,
    WS_PROTOCOL,
    TicketBook,
    bearer_ok,
    host_allowed,
    origin_allowed,
    ws_token_ok,
)
from openbikefit.adapters.capture.frames import StillFrame
from openbikefit.adapters.inference.registry import ModelIntegrityError, ModelNotInstalledError
from openbikefit.adapters.profiles.catalog import ProfileCatalog
from openbikefit.application.ports import PairingService, PairingState, PairingStatus
from openbikefit.application.serialization import (
    analysis_to_dict,
    difference_to_dict,
    num,
    pose_to_list,
)
from openbikefit.application.use_cases.analyze_video import AnalyzeVideoRequest
from openbikefit.application.use_cases.bikes import BikeCatalog, BikeDetail, PositionHistory
from openbikefit.application.use_cases.fit_advice import FitAdvisor, SessionAdvice
from openbikefit.application.use_cases.live_preview import LivePreview, LiveStatus
from openbikefit.application.use_cases.live_recording import RecordingRequest
from openbikefit.application.use_cases.reanalyze import Reanalyze, ReanalyzeRequest
from openbikefit.application.use_cases.sessions import (
    CaptureAngles,
    CaptureDetail,
    SessionCleanup,
    SessionContext,
    SessionDetail,
    SessionQueries,
)
from openbikefit.domain.camera import scale_from_reference
from openbikefit.domain.comparison import Difference
from openbikefit.domain.entities import (
    SETTING_UNITS,
    Position,
    PositionKind,
    PositionRevision,
    Session,
    View,
)
from openbikefit.domain.errors import (
    CalibrationError,
    ConflictError,
    DomainError,
    InsufficientDataError,
    InvalidSettingsError,
    InvalidTrackError,
    NotFoundError,
    UnavailableError,
)
from openbikefit.domain.fit import Profile
from openbikefit.domain.skeleton import Kp
from openbikefit.domain.symptoms import Symptom, SymptomReport

log = logging.getLogger(__name__)

PROBLEM_JSON = "application/problem+json"
ERROR_STATUS: dict[type[DomainError], tuple[int, str]] = {
    NotFoundError: (404, "not_found"),
    ConflictError: (409, "conflict"),
    ModelNotInstalledError: (409, "model_not_installed"),
    ModelIntegrityError: (502, "model_integrity"),
    InsufficientDataError: (422, "insufficient_data"),
    CalibrationError: (422, "calibration"),
    InvalidTrackError: (422, "invalid_track"),
    InvalidSettingsError: (422, "invalid_settings"),
    UnavailableError: (503, "unavailable"),
}


@dataclass
class Services:
    secret: str
    version: s.VersionInfo
    sessions: SessionQueries
    cleanup: SessionCleanup
    bikes: BikeCatalog
    reanalyze: Reanalyze
    read_frame: Callable[[Path, float], StillFrame]
    jobs: JobManager
    live: LivePreview
    profiles: ProfileCatalog
    advisor: FitAdvisor
    models: Callable[[], list[s.ModelOut]]
    video_path: Callable[[str], Path | None]  # capture id → stored video, if kept
    events: Hub[s.EventMessage]
    preview: Hub[bytes]
    pairing: PairingService | None = None  # None: no relay configured
    installer: ModelInstaller | None = None  # None: no model manifest
    tickets: TicketBook = field(default_factory=TicketBook)
    extra_origins: frozenset[str] = frozenset()


class HostGuard:
    """Reject any request whose Host header is not a loopback name (DNS rebinding)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            headers = dict(scope.get("headers") or [])
            host = headers.get(b"host", b"").decode("latin-1")
            if not host_allowed(host):
                if scope["type"] == "http":
                    response = JSONResponse(
                        {
                            "type": "about:blank",
                            "title": "Forbidden host",
                            "status": 403,
                            "code": "forbidden_host",
                        },
                        status_code=403,
                        media_type=PROBLEM_JSON,
                    )
                    await response(scope, receive, send)
                else:
                    await send({"type": "websocket.close", "code": 1008})
                return
        await self.app(scope, receive, send)


def _problem(status: int, code: str, title: str, detail: str | None = None) -> JSONResponse:
    body = s.Problem(title=title, status=status, code=code, detail=detail)
    return JSONResponse(body.model_dump(), status_code=status, media_type=PROBLEM_JSON)


def _job_out(job: Job) -> s.JobOut:
    return s.JobOut(
        id=job.id,
        status=job.status,
        progress=job.progress,
        error=job.error,
        session_id=job.session_id,
        capture_id=job.capture_id,
    )


def _session_out(x: Session) -> s.SessionSummary:
    return s.SessionSummary(
        id=x.id, created_at=x.created_at, note=x.note, revision_id=x.revision_id
    )


def _capture_out(c: CaptureDetail) -> s.CaptureOut:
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
        track_id=c.tracks[-1].id if c.tracks else None,
        analysis=s.AnalysisOut.model_validate(result) if result else None,
        provenance=_provenance_out(c),
    )


def _provenance_out(c: CaptureDetail) -> s.ProvenanceOut | None:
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


def _context_out(c: SessionContext | None) -> s.SessionContextOut | None:
    if c is None:
        return None
    return s.SessionContextOut(
        bike_id=c.bike.id,
        bike_name=c.bike.name,
        position_id=c.position.id,
        position_name=c.position.name,
        position_kind=c.position.kind.value,
    )


def _list_item(d: SessionDetail) -> s.SessionListItem:
    sides = d.latest_by_side()
    headline = sides.get("left") or sides.get("right")
    quality = s.QualityOut.model_validate(headline["quality"]) if headline else None
    knee = headline["metrics"].get("knee_bdc_flexion") if headline else None
    return s.SessionListItem(
        session=_session_out(d.session),
        context=_context_out(d.context),
        views=sorted({c.capture.view.value for c in d.captures}),
        side=headline["side"] if headline else None,
        quality_score=quality.score if quality else None,
        quality_level=quality.level if quality else None,
        can_recommend=quality.can_recommend if quality else False,
        knee_bdc_flexion=knee["median"] if knee else None,
    )


def _angles_out(a: CaptureAngles) -> s.AnglesOut:
    series = a.series
    return s.AnglesOut(
        side=series.side,
        ts=[float(t) for t in series.ts],
        knee_flexion=[num(180.0 - float(v)) for v in series.knee],
        hip_angle=[num(float(v)) for v in series.hip],
        back_angle=[num(float(v)) for v in series.back],
        bdc_indices=list(a.bdc_indices),
    )


def _difference_out(d: Difference) -> s.DifferenceOut:
    return s.DifferenceOut.model_validate(difference_to_dict(d))


def _revision_out(r: PositionRevision) -> s.RevisionOut:
    return s.RevisionOut(
        id=r.id,
        position_id=r.position_id,
        created_at=r.created_at,
        settings=r.settings,
        note=r.note,
    )


def _position_out(p: Position) -> s.PositionOut:
    return s.PositionOut(id=p.id, bike_id=p.bike_id, name=p.name, kind=p.kind.value)


def _bike_out(b: BikeDetail) -> s.BikeOut:
    return s.BikeOut(
        id=b.bike.id,
        name=b.bike.name,
        created_at=b.bike.created_at,
        positions=[_position_out(p) for p in b.positions],
    )


def _profile_out(p: Profile) -> s.ProfileOut:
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


def _report_in(r: s.SymptomReportIO) -> SymptomReport:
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


def _report_out(r: SymptomReport) -> s.SymptomReportIO:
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


def _advice_out(session_id: str, a: SessionAdvice) -> s.AdviceOut:
    adv = a.advice
    return s.AdviceOut(
        session_id=session_id,
        profile_id=a.profile.id,
        referral=adv.referral,
        consult=adv.consult,
        measured=adv.measured,
        missing_views=list(adv.missing_views),
        report=_report_out(a.report),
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


def _detail_out(d: SessionDetail) -> s.SessionDetailOut:
    return s.SessionDetailOut(
        session=_session_out(d.session),
        captures=[_capture_out(c) for c in d.captures],
        revision=_revision_out(d.revision) if d.revision else None,
        context=_context_out(d.context),
        asymmetry=[_difference_out(x) for x in d.asymmetry],
    )


def _history_out(h: PositionHistory) -> s.PositionHistoryOut:
    return s.PositionHistoryOut(
        bike=_bike_out(BikeDetail(h.bike, (h.position,))),
        position=_position_out(h.position),
        entries=[
            s.HistoryEntryOut(
                revision=_revision_out(e.revision),
                adjustment=e.adjustment,
                sessions=[
                    s.MeasuredSessionOut(
                        session=_session_out(m.session),
                        analysis=s.AnalysisOut.model_validate(m.result) if m.result else None,
                    )
                    for m in e.sessions
                ],
                changes=[_difference_out(x) for x in e.changes],
            )
            for e in h.entries
        ],
    )


def _existing_video(video_path: str) -> Path:
    path = Path(video_path)
    if not path.is_absolute() or not path.is_file():
        raise NotFoundError("video_path must be an existing absolute file path")
    return path


def _qr_rows(text: str) -> list[str]:
    code = segno.make(text, error="m")
    return ["".join("1" if module else "0" for module in row) for row in code.matrix]


def _pairing_out(st: PairingStatus) -> s.PairingOut:
    ticket = st.ticket
    showing = st.state in (PairingState.WAITING, PairingState.CONNECTING)
    return s.PairingOut(
        state=st.state.value,
        url=ticket.url if ticket and showing else None,
        expires_at=datetime.fromtimestamp(ticket.expires_at, UTC) if ticket else None,
        error=st.error,
        width=st.width,
        height=st.height,
        qr=_qr_rows(ticket.url) if ticket and showing else None,
    )


def _frame_response(frame: StillFrame) -> Response:
    headers = {
        "X-Frame-Width": str(frame.width),
        "X-Frame-Height": str(frame.height),
        "X-Frame-Time": f"{frame.ts_s:.3f}",
        "Cache-Control": "no-store",
    }
    if frame.duration_s is not None:
        headers["X-Video-Duration"] = f"{frame.duration_s:.3f}"
    return Response(frame.jpeg, media_type="image/jpeg", headers=headers)


def _live_out(st: LiveStatus) -> s.LiveStatusOut:
    r = st.recording
    return s.LiveStatusOut(
        running=st.running,
        source=st.source,
        captured=st.stats.captured,
        processed=st.stats.processed,
        dropped=st.stats.dropped,
        errors=st.stats.errors,
        recording=s.RecordingOut(
            state=r.state.value,
            auto_start=r.auto_start,
            duration_s=r.duration_s,
            elapsed_s=r.elapsed_s,
            frames=r.frames,
            cadence_rpm=num(r.cadence_rpm) if r.cadence_rpm is not None else None,
            job_id=r.job_id,
            error=r.error,
        ),
    )


def create_app(svc: Services) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        loop = asyncio.get_running_loop()
        svc.events.bind(loop)
        svc.preview.bind(loop)
        yield
        svc.live.stop()
        svc.jobs.shutdown()
        if svc.installer is not None:
            svc.installer.shutdown()
        if svc.pairing is not None:
            svc.pairing.close()

    app = FastAPI(
        title="OpenBikeFit engine",
        version=svc.version.engine,
        lifespan=lifespan,
        responses={400: {"model": s.Problem}, 404: {"model": s.Problem}},
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(ALLOWED_ORIGINS | svc.extra_origins),
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Frame-Width", "X-Frame-Height", "X-Frame-Time", "X-Video-Duration"],
    )
    app.add_middleware(HostGuard)

    @app.exception_handler(DomainError)
    async def domain_error(_: Request, exc: DomainError) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        for cls in type(exc).__mro__:
            if cls in ERROR_STATUS:
                status, code = ERROR_STATUS[cls]
                return _problem(status, code, cls.__name__, str(exc))
        return _problem(400, "domain_error", type(exc).__name__, str(exc))

    def auth(authorization: Annotated[str | None, Header()] = None) -> None:
        if not bearer_ok(authorization, svc.secret):
            raise _UnauthorizedError

    @app.exception_handler(_UnauthorizedError)
    async def unauthorized(_: Request, __: _UnauthorizedError) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        return _problem(401, "unauthorized", "Missing or invalid session token")

    protected = [Depends(auth)]

    # system ----------------------------------------------------------------------------------

    @app.get("/health", response_model=s.Health)
    def health() -> s.Health:  # pyright: ignore[reportUnusedFunction]
        return s.Health()

    @app.get("/version", response_model=s.VersionInfo)
    def version() -> s.VersionInfo:  # pyright: ignore[reportUnusedFunction]
        return svc.version

    # catalogue -------------------------------------------------------------------------------

    @app.get("/models", response_model=list[s.ModelOut], dependencies=protected)
    def models() -> list[s.ModelOut]:  # pyright: ignore[reportUnusedFunction]
        return svc.models()

    @app.post("/models/{model_id}/install", status_code=202, dependencies=protected)
    def install_model(model_id: str) -> None:  # pyright: ignore[reportUnusedFunction]
        """Starts the download; ``model.progress`` then ``model.done`` follow on /ws/events."""
        if svc.installer is None:
            raise UnavailableError("no model manifest: models cannot be installed")
        if model_id not in {m.id for m in svc.models()}:
            raise NotFoundError(f"unknown model {model_id!r}")
        svc.installer.install(model_id)

    @app.get("/profiles", response_model=list[s.ProfileOut], dependencies=protected)
    def profiles() -> list[s.ProfileOut]:  # pyright: ignore[reportUnusedFunction]
        return [_profile_out(p) for p in svc.profiles.all()]

    # analyses --------------------------------------------------------------------------------

    @app.post("/analyses", response_model=s.JobOut, status_code=202, dependencies=protected)
    def start_analysis(body: s.AnalyzeRequest) -> s.JobOut:  # pyright: ignore[reportUnusedFunction]
        path = _existing_video(body.video_path)
        svc.profiles.get(body.profile_id)
        revision_id = _revision_for(body.revision_id, body.position_id)
        job = svc.jobs.submit(
            AnalyzeVideoRequest(
                video_path=path,
                view=View(body.view),
                profile_id=body.profile_id,
                side=body.side,
                mm_per_px=body.mm_per_px,
                keep_video=body.keep_video,
                session_id=body.session_id,
                revision_id=revision_id,
            )
        )
        return _job_out(job)

    @app.post(
        "/captures/{capture_id}/reanalyze", response_model=s.AnalysisOut, dependencies=protected
    )
    def reanalyze(capture_id: str, body: s.ReanalyzeRequest) -> s.AnalysisOut:  # pyright: ignore[reportUnusedFunction]
        if body.profile_id is not None:
            svc.profiles.get(body.profile_id)
        result = svc.reanalyze.execute(
            ReanalyzeRequest(
                capture_id=capture_id,
                profile_id=body.profile_id,
                change_scale="mm_per_px" in body.model_fields_set,
                mm_per_px=body.mm_per_px,
            )
        )
        return s.AnalysisOut.model_validate(analysis_to_dict(result))

    # calibration -----------------------------------------------------------------------------

    @app.post(
        "/videos/frame",
        dependencies=protected,
        response_class=Response,
        responses={200: {"content": {"image/jpeg": {}}}},
    )
    def video_frame(body: s.FrameRequest) -> Response:  # pyright: ignore[reportUnusedFunction]
        return _frame_response(svc.read_frame(_existing_video(body.video_path), body.t_s))

    @app.get(
        "/captures/{capture_id}/frame",
        dependencies=protected,
        response_class=Response,
        responses={200: {"content": {"image/jpeg": {}}}},
    )
    def capture_frame(capture_id: str, t_s: float = 0.0) -> Response:  # pyright: ignore[reportUnusedFunction]
        path = svc.video_path(capture_id)
        if path is None:
            raise NotFoundError(f"capture {capture_id} has no stored video")
        return _frame_response(svc.read_frame(path, max(0.0, t_s)))

    @app.post("/calibration/scale", response_model=s.ScaleOut, dependencies=protected)
    def calibration_scale(body: s.ScaleRequest) -> s.ScaleOut:  # pyright: ignore[reportUnusedFunction]
        import numpy as np  # noqa: PLC0415

        a = np.asarray(body.a, dtype=np.float64)
        b = np.asarray(body.b, dtype=np.float64)
        scale = scale_from_reference(
            a, b, body.length_mm, body.object_distance_mm, body.bike_plane_distance_mm
        )
        return s.ScaleOut(mm_per_px=scale.mm_per_px, length_px=float(np.linalg.norm(b - a)))

    # bikes -----------------------------------------------------------------------------------

    @app.get("/bike-settings", response_model=list[s.SettingOut], dependencies=protected)
    def bike_settings() -> list[s.SettingOut]:  # pyright: ignore[reportUnusedFunction]
        return [s.SettingOut(key=k, unit=u) for k, u in SETTING_UNITS.items()]

    @app.get("/bikes", response_model=list[s.BikeOut], dependencies=protected)
    def list_bikes() -> list[s.BikeOut]:  # pyright: ignore[reportUnusedFunction]
        return [_bike_out(b) for b in svc.bikes.list()]

    @app.post("/bikes", response_model=s.BikeOut, status_code=201, dependencies=protected)
    def create_bike(body: s.BikeIn) -> s.BikeOut:  # pyright: ignore[reportUnusedFunction]
        return _bike_out(svc.bikes.create_bike(body.name))

    @app.post("/bikes/{bike_id}/name", status_code=204, dependencies=protected)
    def rename_bike(bike_id: str, body: s.BikeIn) -> Response:  # pyright: ignore[reportUnusedFunction]
        svc.bikes.rename_bike(bike_id, body.name)
        return Response(status_code=204)

    @app.delete("/bikes/{bike_id}", status_code=204, dependencies=protected)
    def delete_bike(bike_id: str) -> Response:  # pyright: ignore[reportUnusedFunction]
        svc.bikes.delete_bike(bike_id)
        return Response(status_code=204)

    @app.post(
        "/bikes/{bike_id}/positions",
        response_model=s.PositionOut,
        status_code=201,
        dependencies=protected,
    )
    def add_position(bike_id: str, body: s.PositionIn) -> s.PositionOut:  # pyright: ignore[reportUnusedFunction]
        return _position_out(svc.bikes.add_position(bike_id, body.name, PositionKind(body.kind)))

    @app.delete("/positions/{position_id}", status_code=204, dependencies=protected)
    def delete_position(position_id: str) -> Response:  # pyright: ignore[reportUnusedFunction]
        svc.bikes.delete_position(position_id)
        return Response(status_code=204)

    @app.post(
        "/positions/{position_id}/revisions",
        response_model=s.RevisionOut,
        status_code=201,
        dependencies=protected,
    )
    def add_revision(position_id: str, body: s.RevisionIn) -> s.RevisionOut:  # pyright: ignore[reportUnusedFunction]
        return _revision_out(svc.bikes.add_revision(position_id, body.settings, body.note))

    @app.get(
        "/positions/{position_id}/history",
        response_model=s.PositionHistoryOut,
        dependencies=protected,
    )
    def position_history(position_id: str) -> s.PositionHistoryOut:  # pyright: ignore[reportUnusedFunction]
        return _history_out(svc.bikes.history(position_id))

    @app.get("/jobs/{job_id}", response_model=s.JobOut, dependencies=protected)
    def get_job(job_id: str) -> s.JobOut:  # pyright: ignore[reportUnusedFunction]
        return _job_out(svc.jobs.get(job_id))

    # sessions --------------------------------------------------------------------------------

    @app.get("/sessions", response_model=list[s.SessionListItem], dependencies=protected)
    def list_sessions() -> list[s.SessionListItem]:  # pyright: ignore[reportUnusedFunction]
        return [_list_item(d) for d in svc.sessions.details()]

    @app.get("/captures/{capture_id}/angles", response_model=s.AnglesOut, dependencies=protected)
    def capture_angles(capture_id: str) -> s.AnglesOut:  # pyright: ignore[reportUnusedFunction]
        return _angles_out(svc.sessions.capture_angles(capture_id))

    @app.get("/sessions/{session_id}", response_model=s.SessionDetailOut, dependencies=protected)
    def get_session(session_id: str) -> s.SessionDetailOut:  # pyright: ignore[reportUnusedFunction]
        return _detail_out(svc.sessions.detail(session_id))

    @app.get(
        "/sessions/{session_id}/export", response_model=s.SessionExport, dependencies=protected
    )
    def export_session(session_id: str) -> s.SessionExport:  # pyright: ignore[reportUnusedFunction]
        return s.SessionExport(
            exported_at=datetime.now(UTC),
            engine=svc.version,
            detail=_detail_out(svc.sessions.detail(session_id)),
        )

    @app.get(
        "/sessions/{session_id}/symptoms", response_model=s.SymptomReportIO, dependencies=protected
    )
    def get_symptoms(session_id: str) -> s.SymptomReportIO:  # pyright: ignore[reportUnusedFunction]
        return _report_out(svc.advisor.report(session_id))

    @app.put("/sessions/{session_id}/symptoms", status_code=204, dependencies=protected)
    def put_symptoms(session_id: str, body: s.SymptomReportIO) -> Response:  # pyright: ignore[reportUnusedFunction]
        svc.advisor.save(session_id, _report_in(body))
        return Response(status_code=204)

    @app.get("/sessions/{session_id}/advice", response_model=s.AdviceOut, dependencies=protected)
    def get_advice(session_id: str, profile_id: str = "road-endurance") -> s.AdviceOut:  # pyright: ignore[reportUnusedFunction]
        return _advice_out(session_id, svc.advisor.advise(session_id, profile_id))

    @app.delete("/sessions/{session_id}", status_code=204, dependencies=protected)
    def delete_session(session_id: str) -> Response:  # pyright: ignore[reportUnusedFunction]
        svc.cleanup.delete_session(session_id)
        return Response(status_code=204)

    @app.get("/tracks/{track_id}", response_model=s.TrackOut, dependencies=protected)
    def get_track(track_id: str) -> s.TrackOut:  # pyright: ignore[reportUnusedFunction]
        t = svc.sessions.track(track_id)
        return s.TrackOut(
            ts=[float(x) for x in t.ts],
            points=[pose_to_list(t.pose(i)) for i in range(len(t))],
            keypoints=[k.name.lower() for k in Kp],
        )

    @app.delete("/captures/{capture_id}/video", status_code=204, dependencies=protected)
    def delete_video(capture_id: str) -> Response:  # pyright: ignore[reportUnusedFunction]
        svc.cleanup.delete_video(capture_id)
        return Response(status_code=204)

    @app.post(
        "/captures/{capture_id}/video-ticket", response_model=s.VideoTicket, dependencies=protected
    )
    def video_ticket(capture_id: str) -> s.VideoTicket:  # pyright: ignore[reportUnusedFunction]
        if svc.video_path(capture_id) is None:
            raise NotFoundError(f"capture {capture_id} has no stored video")
        token = svc.tickets.issue(capture_id)
        return s.VideoTicket(url=f"/captures/{capture_id}/video?ticket={token}", expires_in_s=600)

    @app.get("/captures/{capture_id}/video", response_model=None)
    def get_video(capture_id: str, ticket: str) -> Response:  # pyright: ignore[reportUnusedFunction]
        if not svc.tickets.check(ticket, capture_id):
            return _problem(401, "unauthorized", "Invalid or expired video ticket")
        path = svc.video_path(capture_id)
        if path is None:
            raise NotFoundError(f"capture {capture_id} has no stored video")
        return FileResponse(path)

    @app.get("/storage", response_model=s.StorageOut, dependencies=protected)
    def storage() -> s.StorageOut:  # pyright: ignore[reportUnusedFunction]
        return s.StorageOut(videos_bytes=svc.cleanup.disk_usage_bytes())

    # live ------------------------------------------------------------------------------------

    @app.post("/live/start", response_model=s.LiveStatusOut, dependencies=protected)
    def live_start(body: s.LiveStartRequest) -> s.LiveStatusOut:  # pyright: ignore[reportUnusedFunction]
        return _live_out(svc.live.start(body.source, body.side, body.profile_id))

    def _revision_for(revision_id: str | None, position_id: str | None) -> str | None:
        """Measure ``position_id`` with its latest settings (created empty if none)."""
        if revision_id is None and position_id is not None:
            latest = svc.bikes.latest_revision(position_id)
            revision_id = (latest or svc.bikes.add_revision(position_id, {})).id
        return revision_id

    @app.post("/live/record", response_model=s.LiveStatusOut, dependencies=protected)
    def live_record(body: s.LiveRecordRequest) -> s.LiveStatusOut:  # pyright: ignore[reportUnusedFunction]
        """Arms a reference recording: it starts on a steady cadence (or at once), lasts
        ``duration_s``, then goes to the reference analysis (``recording.job_id``)."""
        svc.profiles.get(body.profile_id)
        analysis = AnalyzeVideoRequest(
            video_path=Path(),
            view=View(body.view),
            profile_id=body.profile_id,
            side=body.side,
            mm_per_px=body.mm_per_px,
            keep_video=body.keep_video,
            session_id=body.session_id,
            revision_id=_revision_for(body.revision_id, body.position_id),
        )
        return _live_out(
            svc.live.record(RecordingRequest(body.auto_start, body.duration_s, analysis))
        )

    @app.post("/live/record/stop", response_model=s.LiveStatusOut, dependencies=protected)
    def live_record_stop() -> s.LiveStatusOut:  # pyright: ignore[reportUnusedFunction]
        """Ends the recording now: analysed if at least 10 s long, discarded otherwise."""
        return _live_out(svc.live.stop_recording())

    @app.delete("/live/record", response_model=s.LiveStatusOut, dependencies=protected)
    def live_record_cancel() -> s.LiveStatusOut:  # pyright: ignore[reportUnusedFunction]
        return _live_out(svc.live.cancel_recording())

    @app.post("/live/stop", response_model=s.LiveStatusOut, dependencies=protected)
    def live_stop() -> s.LiveStatusOut:  # pyright: ignore[reportUnusedFunction]
        return _live_out(svc.live.stop())

    def pairing() -> PairingService:
        if svc.pairing is None:
            raise UnavailableError(
                "phone pairing is not configured (OBF_RELAY_URL and OBF_CAMERA_PAGE_URL)"
            )
        return svc.pairing

    @app.post("/pairing", response_model=s.PairingOut, dependencies=protected)
    def pairing_start() -> s.PairingOut:  # pyright: ignore[reportUnusedFunction]
        return _pairing_out(pairing().start())

    @app.get("/pairing", response_model=s.PairingOut, dependencies=protected)
    def pairing_status() -> s.PairingOut:  # pyright: ignore[reportUnusedFunction]
        if svc.pairing is None:
            return s.PairingOut(state="idle", error="unavailable")
        return _pairing_out(svc.pairing.status())

    @app.delete("/pairing", response_model=s.PairingOut, dependencies=protected)
    def pairing_stop() -> s.PairingOut:  # pyright: ignore[reportUnusedFunction]
        if svc.live.status().source == "phone":
            svc.live.stop()
        return _pairing_out(pairing().stop())

    @app.get("/live", response_model=s.LiveStatusOut, dependencies=protected)
    def live_status() -> s.LiveStatusOut:  # pyright: ignore[reportUnusedFunction]
        return _live_out(svc.live.status())

    # websockets ------------------------------------------------------------------------------

    async def accept(ws: WebSocket) -> bool:
        protocols = [p.strip() for p in ws.headers.get("sec-websocket-protocol", "").split(",")]
        if not origin_allowed(ws.headers.get("origin"), svc.extra_origins) or not ws_token_ok(
            protocols, svc.secret
        ):
            await ws.close(code=1008)
            return False
        await ws.accept(subprotocol=WS_PROTOCOL)
        return True

    @app.websocket("/ws/events")
    async def ws_events(ws: WebSocket) -> None:  # pyright: ignore[reportUnusedFunction]
        if not await accept(ws):
            return
        queue = svc.events.subscribe()
        try:
            while True:
                event = await queue.get()
                await ws.send_text(event.model_dump_json())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            svc.events.unsubscribe(queue)
            with contextlib.suppress(RuntimeError):
                await ws.close()

    @app.websocket("/ws/preview")
    async def ws_preview(ws: WebSocket) -> None:  # pyright: ignore[reportUnusedFunction]
        if not await accept(ws):
            return
        queue = svc.preview.subscribe()
        try:
            while True:
                await ws.send_bytes(await queue.get())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            svc.preview.unsubscribe(queue)

    return app


class _UnauthorizedError(Exception):
    pass
