"""FastAPI application: REST routes, the event WebSocket and the binary preview WebSocket."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from openbikefit.adapters.api import schemas as s
from openbikefit.adapters.api.hub import Hub
from openbikefit.adapters.api.jobs import Job, JobManager
from openbikefit.adapters.api.security import (
    ALLOWED_ORIGINS,
    WS_PROTOCOL,
    TicketBook,
    bearer_ok,
    host_allowed,
    origin_allowed,
    ws_token_ok,
)
from openbikefit.adapters.inference.registry import ModelIntegrityError, ModelNotInstalledError
from openbikefit.adapters.profiles.catalog import ProfileCatalog
from openbikefit.application.serialization import pose_to_list
from openbikefit.application.use_cases.analyze_video import AnalyzeVideoRequest
from openbikefit.application.use_cases.live_preview import LivePreview, LiveStatus
from openbikefit.application.use_cases.sessions import (
    CaptureDetail,
    SessionCleanup,
    SessionQueries,
)
from openbikefit.domain.entities import Session, View
from openbikefit.domain.errors import (
    CalibrationError,
    ConflictError,
    DomainError,
    InsufficientDataError,
    InvalidTrackError,
    NotFoundError,
)
from openbikefit.domain.skeleton import Kp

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
}


@dataclass
class Services:
    secret: str
    version: s.VersionInfo
    sessions: SessionQueries
    cleanup: SessionCleanup
    jobs: JobManager
    live: LivePreview
    profiles: ProfileCatalog
    models: Callable[[], list[s.ModelOut]]
    video_path: Callable[[str], Path | None]  # capture id → stored video, if kept
    events: Hub[s.EventMessage]
    preview: Hub[bytes]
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
    )


def _live_out(st: LiveStatus) -> s.LiveStatusOut:
    return s.LiveStatusOut(
        running=st.running,
        source=st.source,
        captured=st.stats.captured,
        processed=st.stats.processed,
        dropped=st.stats.dropped,
        errors=st.stats.errors,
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

    app = FastAPI(
        title="OpenBikeFit engine",
        version=svc.version.engine,
        lifespan=lifespan,
        responses={400: {"model": s.Problem}, 404: {"model": s.Problem}},
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(ALLOWED_ORIGINS | svc.extra_origins),
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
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

    @app.get("/profiles", response_model=list[s.ProfileOut], dependencies=protected)
    def profiles() -> list[s.ProfileOut]:  # pyright: ignore[reportUnusedFunction]
        return [
            s.ProfileOut(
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
            )
            for p in svc.profiles.all()
        ]

    # analyses --------------------------------------------------------------------------------

    @app.post("/analyses", response_model=s.JobOut, status_code=202, dependencies=protected)
    def start_analysis(body: s.AnalyzeRequest) -> s.JobOut:  # pyright: ignore[reportUnusedFunction]
        path = Path(body.video_path)
        if not path.is_absolute() or not path.is_file():
            raise NotFoundError("video_path must be an existing absolute file path")
        svc.profiles.get(body.profile_id)
        job = svc.jobs.submit(
            AnalyzeVideoRequest(
                video_path=path,
                view=View(body.view),
                profile_id=body.profile_id,
                side=body.side,
                mm_per_px=body.mm_per_px,
                keep_video=body.keep_video,
                session_id=body.session_id,
            )
        )
        return _job_out(job)

    @app.get("/jobs/{job_id}", response_model=s.JobOut, dependencies=protected)
    def get_job(job_id: str) -> s.JobOut:  # pyright: ignore[reportUnusedFunction]
        return _job_out(svc.jobs.get(job_id))

    # sessions --------------------------------------------------------------------------------

    @app.get("/sessions", response_model=list[s.SessionSummary], dependencies=protected)
    def list_sessions() -> list[s.SessionSummary]:  # pyright: ignore[reportUnusedFunction]
        return [_session_out(x) for x in svc.sessions.list()]

    @app.get("/sessions/{session_id}", response_model=s.SessionDetailOut, dependencies=protected)
    def get_session(session_id: str) -> s.SessionDetailOut:  # pyright: ignore[reportUnusedFunction]
        d = svc.sessions.detail(session_id)
        return s.SessionDetailOut(
            session=_session_out(d.session), captures=[_capture_out(c) for c in d.captures]
        )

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
        return _live_out(svc.live.start(body.source, body.side))

    @app.post("/live/stop", response_model=s.LiveStatusOut, dependencies=protected)
    def live_stop() -> s.LiveStatusOut:  # pyright: ignore[reportUnusedFunction]
        return _live_out(svc.live.stop())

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
