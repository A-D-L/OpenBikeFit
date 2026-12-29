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

from openbikefit.adapters.api import convert as cv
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
    num,
    pose_to_list,
)
from openbikefit.application.use_cases.analyze_video import AnalyzeVideoRequest
from openbikefit.application.use_cases.bikes import BikeCatalog
from openbikefit.application.use_cases.fit_advice import FitAdvisor
from openbikefit.application.use_cases.live_preview import LivePreview, LiveStatus
from openbikefit.application.use_cases.live_recording import RecordingRequest
from openbikefit.application.use_cases.reanalyze import Reanalyze, ReanalyzeRequest
from openbikefit.application.use_cases.sessions import (
    SessionCleanup,
    SessionEditor,
    SessionQueries,
)
from openbikefit.domain.camera import scale_from_reference
from openbikefit.domain.entities import SETTING_UNITS, View
from openbikefit.domain.errors import (
    CalibrationError,
    ConflictError,
    DomainError,
    InsufficientDataError,
    InvalidSettingsError,
    InvalidTrackError,
    NotFoundError,
    PhoneNotConnectedError,
    UnavailableError,
)
from openbikefit.domain.skeleton import Kp

log = logging.getLogger(__name__)

PROBLEM_JSON = "application/problem+json"
WEBM = "video/webm"
ERROR_STATUS: dict[type[DomainError], tuple[int, str]] = {
    NotFoundError: (404, "not_found"),
    ConflictError: (409, "conflict"),
    PhoneNotConnectedError: (409, "phone_not_connected"),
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
    editor: SessionEditor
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
    playback_path: Callable[[str], Path | None]  # capture id → its playback copy, if any
    events: Hub[s.EventMessage]
    preview: Hub[bytes]
    pairing: PairingService | None = None  # None: no relay configured
    installer: ModelInstaller | None = None  # None: no model manifest
    agent: s.AgentOut | None = None  # None: no MCP launch command known
    acceleration: Callable[[], s.AccelerationOut] | None = None  # None: not reported
    retry_gpu: Callable[[], None] | None = None  # analysis on the GPU again after a failure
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
        kind=job.kind,
        source=job.source,
        name=job.name,
        view=job.view.value if job.view else None,
        bike_id=job.bike_id,
        error=job.error,
        session_id=job.session_id,
        capture_id=job.capture_id,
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
    connected = st.state is PairingState.CONNECTED
    motion = st.motion if connected else None
    roll = st.roll_deg if connected else None
    return s.PairingOut(
        state=st.state.value,
        url=ticket.url if ticket and showing else None,
        expires_at=datetime.fromtimestamp(ticket.expires_at, UTC) if ticket else None,
        error=st.error,
        width=st.width,
        height=st.height,
        fps=round(st.fps, 1) if st.fps is not None else None,
        motion=motion.value if motion is not None else None,
        roll_deg=round(roll, 1) if roll is not None else None,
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
            delay_s=r.delay_s,
            starts_in_s=num(r.starts_in_s) if r.starts_in_s is not None else None,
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
        return [cv.profile_out(p) for p in svc.profiles.all()]

    # analyses --------------------------------------------------------------------------------

    @app.post("/analyses", response_model=s.JobOut, status_code=202, dependencies=protected)
    def start_analysis(body: s.AnalyzeRequest) -> s.JobOut:  # pyright: ignore[reportUnusedFunction]
        path = _existing_video(body.video_path)
        svc.profiles.get(body.profile_id)
        if body.bike_id is not None:
            svc.bikes.get(body.bike_id)
        job = svc.jobs.submit(
            AnalyzeVideoRequest(
                video_path=path,
                view=None if body.view == "auto" else View(body.view),
                profile_id=body.profile_id,
                side=body.side,
                mm_per_px=body.mm_per_px,
                keep_video=body.keep_video,
                session_id=body.session_id,
                bike_id=body.bike_id,
                settings=body.settings,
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
                side=body.side,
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
        return [cv.bike_out(b) for b in svc.bikes.list()]

    @app.post("/bikes", response_model=s.BikeOut, status_code=201, dependencies=protected)
    def create_bike(body: s.BikeIn) -> s.BikeOut:  # pyright: ignore[reportUnusedFunction]
        return cv.bike_out(svc.bikes.create_bike(body.name))

    @app.post("/bikes/{bike_id}/name", status_code=204, dependencies=protected)
    def rename_bike(bike_id: str, body: s.BikeIn) -> Response:  # pyright: ignore[reportUnusedFunction]
        svc.bikes.rename_bike(bike_id, body.name)
        return Response(status_code=204)

    @app.delete("/bikes/{bike_id}", status_code=204, dependencies=protected)
    def delete_bike(bike_id: str, analyses: bool = False) -> Response:  # pyright: ignore[reportUnusedFunction]
        """The bike alone (its analyses stay, without a bike), or with its analyses: their
        measures and videos are deleted too. Refused while an analysis of the bike is under way."""
        session_ids = svc.bikes.session_ids(bike_id)
        if any(job.bike_id == bike_id for job in svc.jobs.active()):
            raise ConflictError(f"an analysis of bike {bike_id} is under way")
        if analyses:
            for session_id in session_ids:
                remove_session(session_id)
        svc.bikes.delete_bike(bike_id)  # last: what fails before can be tried again
        return Response(status_code=204)

    @app.get("/bikes/{bike_id}/analyses", response_model=s.BikeHistoryOut, dependencies=protected)
    def bike_analyses(bike_id: str) -> s.BikeHistoryOut:  # pyright: ignore[reportUnusedFunction]
        """The bike's analyses, oldest first, each compared with the previous one."""
        return cv.bike_history_out(svc.bikes.history(bike_id))

    @app.get("/jobs", response_model=list[s.JobOut], dependencies=protected)
    def active_jobs() -> list[s.JobOut]:  # pyright: ignore[reportUnusedFunction]
        """Jobs running, paused or waiting, the current one first (issue #58)."""
        return [_job_out(job) for job in svc.jobs.active()]

    @app.post("/jobs/{job_id}/pause", response_model=s.JobOut, dependencies=protected)
    def pause_job(job_id: str) -> s.JobOut:  # pyright: ignore[reportUnusedFunction]
        return _job_out(svc.jobs.pause(job_id))

    @app.post("/jobs/{job_id}/resume", response_model=s.JobOut, dependencies=protected)
    def resume_job(job_id: str) -> s.JobOut:  # pyright: ignore[reportUnusedFunction]
        return _job_out(svc.jobs.resume(job_id))

    @app.post("/jobs/{job_id}/cancel", response_model=s.JobOut, dependencies=protected)
    def cancel_job(job_id: str) -> s.JobOut:  # pyright: ignore[reportUnusedFunction]
        """Stops the job; an analysis leaves nothing behind, a live recording is deleted."""
        return _job_out(svc.jobs.cancel(job_id))

    @app.get("/jobs/{job_id}", response_model=s.JobOut, dependencies=protected)
    def get_job(job_id: str) -> s.JobOut:  # pyright: ignore[reportUnusedFunction]
        return _job_out(svc.jobs.get(job_id))

    # sessions --------------------------------------------------------------------------------

    @app.get("/sessions", response_model=list[s.SessionListItem], dependencies=protected)
    def list_sessions() -> list[s.SessionListItem]:  # pyright: ignore[reportUnusedFunction]
        return [cv.list_item(d) for d in svc.sessions.details()]

    @app.get("/captures/{capture_id}/angles", response_model=s.AnglesOut, dependencies=protected)
    def capture_angles(capture_id: str) -> s.AnglesOut:  # pyright: ignore[reportUnusedFunction]
        return cv.angles_out(svc.sessions.capture_angles(capture_id))

    @app.get("/sessions/{session_id}", response_model=s.SessionDetailOut, dependencies=protected)
    def get_session(session_id: str) -> s.SessionDetailOut:  # pyright: ignore[reportUnusedFunction]
        return session_out(session_id)

    def session_out(session_id: str) -> s.SessionDetailOut:
        detail = svc.sessions.detail(session_id)
        return cv.detail_out(
            detail, svc.bikes.comparison(session_id), svc.sessions.filmed_sides(detail)
        )

    # Small idempotent PUTs rather than PATCH: CORS lets the interface use GET, POST, PUT and
    # DELETE only.
    @app.put("/sessions/{session_id}/title", status_code=204, dependencies=protected)
    def put_title(session_id: str, body: s.SessionTitleIn) -> Response:  # pyright: ignore[reportUnusedFunction]
        svc.editor.rename(session_id, body.title)
        return Response(status_code=204)

    @app.put("/sessions/{session_id}/bike", status_code=204, dependencies=protected)
    def put_bike(session_id: str, body: s.SessionBikeIn) -> Response:  # pyright: ignore[reportUnusedFunction]
        svc.editor.assign_bike(session_id, body.bike_id)
        return Response(status_code=204)

    @app.put("/sessions/{session_id}/settings", status_code=204, dependencies=protected)
    def put_settings(session_id: str, body: s.SessionSettingsIn) -> Response:  # pyright: ignore[reportUnusedFunction]
        svc.editor.set_settings(session_id, body.settings)
        return Response(status_code=204)

    @app.get(
        "/sessions/{session_id}/export", response_model=s.SessionExport, dependencies=protected
    )
    def export_session(session_id: str) -> s.SessionExport:  # pyright: ignore[reportUnusedFunction]
        return s.SessionExport(
            exported_at=datetime.now(UTC),
            engine=svc.version,
            detail=session_out(session_id),
        )

    @app.get(
        "/sessions/{session_id}/symptoms", response_model=s.SymptomReportIO, dependencies=protected
    )
    def get_symptoms(session_id: str) -> s.SymptomReportIO:  # pyright: ignore[reportUnusedFunction]
        return cv.report_out(svc.advisor.report(session_id))

    @app.put("/sessions/{session_id}/symptoms", status_code=204, dependencies=protected)
    def put_symptoms(session_id: str, body: s.SymptomReportIO) -> Response:  # pyright: ignore[reportUnusedFunction]
        svc.advisor.save(session_id, cv.report_in(body))
        return Response(status_code=204)

    @app.get("/sessions/{session_id}/advice", response_model=s.AdviceOut, dependencies=protected)
    def get_advice(session_id: str, profile_id: str = "road-endurance") -> s.AdviceOut:  # pyright: ignore[reportUnusedFunction]
        return cv.advice_out(session_id, svc.advisor.advise(session_id, profile_id))

    @app.delete("/sessions/{session_id}", status_code=204, dependencies=protected)
    def delete_session(session_id: str) -> Response:  # pyright: ignore[reportUnusedFunction]
        remove_session(session_id)
        return Response(status_code=204)

    def remove_session(session_id: str) -> None:
        """The analysis, its measures and its videos; a copy being made is stopped first."""
        svc.jobs.drop_copies(c.capture.id for c in svc.sessions.detail(session_id).captures)
        svc.cleanup.delete_session(session_id)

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
        svc.jobs.drop_copies([capture_id])
        svc.cleanup.delete_video(capture_id)
        return Response(status_code=204)

    @app.post(
        "/captures/{capture_id}/video-ticket", response_model=s.VideoTicket, dependencies=protected
    )
    def video_ticket(capture_id: str) -> s.VideoTicket:  # pyright: ignore[reportUnusedFunction]
        if replay_path(capture_id) is None:
            raise NotFoundError(f"capture {capture_id} has no stored video")
        token = svc.tickets.issue(capture_id)
        return s.VideoTicket(url=f"/captures/{capture_id}/video?ticket={token}", expires_in_s=600)

    @app.get("/captures/{capture_id}/video", response_model=None)
    def get_video(capture_id: str, ticket: str) -> Response:  # pyright: ignore[reportUnusedFunction]
        if not svc.tickets.check(ticket, capture_id):
            return _problem(401, "unauthorized", "Invalid or expired video ticket")
        path = replay_path(capture_id)
        if path is None:
            raise NotFoundError(f"capture {capture_id} has no stored video")
        media_type = WEBM if path.suffix.lower() == ".webm" else None
        return FileResponse(path, media_type=media_type)

    def replay_path(capture_id: str) -> Path | None:
        """The playback copy when there is one (#42), else the stored video as it was kept."""
        return svc.playback_path(capture_id) or svc.video_path(capture_id)

    @app.get(
        "/captures/{capture_id}/playback", response_model=s.PlaybackOut, dependencies=protected
    )
    def get_playback(capture_id: str) -> s.PlaybackOut:  # pyright: ignore[reportUnusedFunction]
        playback = svc.sessions.playback(capture_id)
        return s.PlaybackOut(fps=playback.fps, ts=list(playback.ts))

    @app.post(
        "/captures/{capture_id}/playback",
        response_model=s.JobOut,
        status_code=202,
        dependencies=protected,
    )
    def prepare_playback(capture_id: str) -> s.JobOut:  # pyright: ignore[reportUnusedFunction]
        """Make the playback copy of a capture analysed without one (a background job)."""
        return _job_out(svc.jobs.submit_playback(capture_id))

    @app.get("/agent", response_model=s.AgentOut, dependencies=protected)
    def agent() -> s.AgentOut:  # pyright: ignore[reportUnusedFunction]
        if svc.agent is None:
            raise NotFoundError("no MCP launch command for this engine")
        return svc.agent

    @app.get("/acceleration", response_model=s.AccelerationOut, dependencies=protected)
    def acceleration() -> s.AccelerationOut:  # pyright: ignore[reportUnusedFunction]
        if svc.acceleration is None:
            raise UnavailableError("this engine does not report its accelerators")
        return svc.acceleration()

    @app.post("/acceleration/retry", response_model=s.AccelerationOut, dependencies=protected)
    def retry_gpu() -> s.AccelerationOut:  # pyright: ignore[reportUnusedFunction]
        """After a GPU failure: start the next analysis on the GPU again."""
        if svc.acceleration is None or svc.retry_gpu is None:
            raise UnavailableError("this engine does not report its accelerators")
        svc.retry_gpu()
        return svc.acceleration()

    @app.get("/storage", response_model=s.StorageOut, dependencies=protected)
    def storage() -> s.StorageOut:  # pyright: ignore[reportUnusedFunction]
        return s.StorageOut(videos_bytes=svc.cleanup.disk_usage_bytes())

    # live ------------------------------------------------------------------------------------

    @app.post("/live/start", response_model=s.LiveStatusOut, dependencies=protected)
    def live_start(body: s.LiveStartRequest) -> s.LiveStatusOut:  # pyright: ignore[reportUnusedFunction]
        return _live_out(svc.live.start(body.source, body.side, body.profile_id))

    @app.post("/live/record", response_model=s.LiveStatusOut, dependencies=protected)
    def live_record(body: s.LiveRecordRequest) -> s.LiveStatusOut:  # pyright: ignore[reportUnusedFunction]
        """Arms a reference recording: after ``delay_s`` (time to get on the bike, state
        ``countdown``) it starts on a steady cadence (or at once), lasts ``duration_s``, then goes
        to the reference analysis (``recording.job_id``)."""
        svc.profiles.get(body.profile_id)
        if body.bike_id is not None:
            svc.bikes.get(body.bike_id)
        analysis = AnalyzeVideoRequest(
            video_path=Path(),
            view=None if body.view == "auto" else View(body.view),
            profile_id=body.profile_id,
            side=body.side,
            mm_per_px=body.mm_per_px,
            keep_video=body.keep_video,
            session_id=body.session_id,
            bike_id=body.bike_id,
            settings=body.settings,
        )
        request = RecordingRequest(
            auto_start=body.auto_start,
            duration_s=body.duration_s,
            delay_s=body.delay_s,
            analysis=analysis,
        )
        return _live_out(svc.live.record(request))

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
            raise UnavailableError("phone pairing is not configured")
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
        live = svc.live.status()
        if live.running and live.source == "phone":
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
