"""Composition root: the only place that assembles concrete implementations.

The engine binds to port 0 on 127.0.0.1 and announces the real port on stdout as one JSON line,
so the Tauri shell never races for a port (ARCHITECTURE.md §3).
"""

from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import platform
import socket
import sys
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache, partial
from pathlib import Path

import onnxruntime as ort
import platformdirs
import uvicorn

from openbikefit import PROTOCOL_VERSION, __version__
from openbikefit.adapters.api.app import Services, create_app
from openbikefit.adapters.api.hub import PREVIEW_QUEUE_SIZE, Hub
from openbikefit.adapters.api.jobs import JobManager
from openbikefit.adapters.api.models import ModelInstaller, Progress
from openbikefit.adapters.api.preview import (
    PreviewPublisher,
    SummaryPublisher,
    shrink_for_preview,
)
from openbikefit.adapters.api.schemas import (
    AccelerationOut,
    AgentOut,
    EventMessage,
    ModelOut,
    VersionInfo,
)
from openbikefit.adapters.api.security import new_secret
from openbikefit.adapters.capture.frames import read_frame
from openbikefit.adapters.capture.playback import open_playback_encoder
from openbikefit.adapters.capture.recorder import OpenCvRecorder, discard_recording
from openbikefit.adapters.capture.sources import SyntheticSource, VideoFileSource, WebcamSource
from openbikefit.adapters.inference.factory import (
    DEFAULT_MODEL,
    SUPPORTED_RUNTIMES,
    build_processor,
)
from openbikefit.adapters.inference.fake import SimulatedPoseProcessor
from openbikefit.adapters.inference.onnx import CPU_THREADS, make_session
from openbikefit.adapters.inference.providers import (
    AcceleratorMode,
    live_providers,
    parse_accelerator_mode,
    reference_cpu_threads,
    reference_providers,
    windows_display_adapters,
)
from openbikefit.adapters.inference.reference import (
    CRASH_MARKER_FILE,
    CrashMarker,
    ReferenceProcessors,
)
from openbikefit.adapters.inference.registry import ModelRegistry
from openbikefit.adapters.inference.turns import GpuTurns
from openbikefit.adapters.mcp.server import Consultation, create_server
from openbikefit.adapters.phone_link.relay import (
    DEFAULT_CAMERA_PAGE,
    DEFAULT_RELAYS,
    PairingConfig,
)
from openbikefit.adapters.phone_link.simulated import SimulatedPairing
from openbikefit.adapters.phone_link.webrtc import WebRtcPairing
from openbikefit.adapters.profiles.catalog import ProfileCatalog
from openbikefit.adapters.storage.files import FileVideoStore, ParquetTrackStore
from openbikefit.adapters.storage.sqlite import SqliteRepository
from openbikefit.application.ports import FrameSource, PairingService, PoseFrameProcessor
from openbikefit.application.use_cases.analyze_video import AnalyzeVideo
from openbikefit.application.use_cases.bikes import BikeCatalog
from openbikefit.application.use_cases.fit_advice import FitAdvisor
from openbikefit.application.use_cases.live_preview import LivePreview, RecordingPorts
from openbikefit.application.use_cases.playback import PlaybackMaker, PreparePlayback
from openbikefit.application.use_cases.reanalyze import Reanalyze
from openbikefit.application.use_cases.sessions import SessionCleanup, SessionEditor, SessionQueries
from openbikefit.domain.analysis import ALGORITHM_VERSION
from openbikefit.domain.errors import NotFoundError

log = logging.getLogger("openbikefit")

APP_NAME = "OpenBikeFit"
SECRET_ENV = "OBF_SESSION_SECRET"
LOOPBACK = "127.0.0.1"


@dataclass(frozen=True, slots=True)
class Config:
    data_dir: Path
    models_dir: Path
    manifest: Path
    model_id: str = DEFAULT_MODEL
    simulated: bool = False  # synthetic camera + simulated pose: no weights needed
    extra_origins: frozenset[str] = frozenset()
    pairing: PairingConfig | None = None  # phone pairing; None = not available

    @staticmethod
    def default(simulated: bool = False) -> Config:
        data = Path(os.environ.get("OBF_DATA_DIR") or platformdirs.user_data_dir(APP_NAME, False))
        return Config(
            data_dir=data,
            models_dir=Path(os.environ.get("OBF_MODELS_DIR") or data / "models"),
            manifest=Path(os.environ.get("OBF_MANIFEST") or _find_manifest()),
            simulated=simulated,
            pairing=pairing_from_env(),
        )


def pairing_from_env() -> PairingConfig:
    """The published camera page and public relays, unless the environment names others."""
    page = os.environ.get("OBF_CAMERA_PAGE_URL") or DEFAULT_CAMERA_PAGE
    listed = os.environ.get("OBF_PAIRING_RELAYS", "")
    relays = tuple(r.strip() for r in listed.split(",") if r.strip()) or DEFAULT_RELAYS
    return PairingConfig(page, relays)


def _find_manifest() -> Path:
    """``models/manifest.json`` of the repository in development, or next to the package."""
    return _find_repo_file(Path("models") / "manifest.json")


def _find_repo_file(relative: Path) -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / relative
        if candidate.is_file():
            return candidate
    return here.parent / relative.name


LITERATURE = Path("docs") / "BIKEFITTING.md"
LITERATURE_MISSING = "The literature synthesis is not installed with this engine."


def read_literature() -> str:
    path = _find_repo_file(LITERATURE)
    return path.read_text(encoding="utf-8") if path.is_file() else LITERATURE_MISSING


class LazyProcessor:
    """Loads the model on first use (seconds of start-up saved) and shares it between users."""

    def __init__(self, factory: Callable[[], PoseFrameProcessor]) -> None:
        self._factory = factory
        self._instance: PoseFrameProcessor | None = None
        self._lock = threading.Lock()

    def get(self) -> PoseFrameProcessor:
        with self._lock:
            if self._instance is None:
                self._instance = self._factory()
            return self._instance


ACCELERATOR_ENV = "OBF_ACCELERATOR"  # auto (default), live (GPU for live only) or cpu


def accelerator_mode() -> AcceleratorMode:
    return parse_accelerator_mode(os.environ.get(ACCELERATOR_ENV))


def available_providers() -> list[str]:
    return [str(p) for p in ort.get_available_providers()]  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]


@cache
def display_adapters() -> tuple[str, ...]:
    """Queried once: it takes a second on Windows and does not change while the engine runs."""
    return tuple(windows_display_adapters())


def live_choice() -> tuple[str, ...]:
    """The live preview: on the GPU when there is one, FP16 allowed (§13)."""
    chosen = live_providers(available_providers(), display_adapters(), accelerator_mode())
    log.info("live preview providers: %s", ", ".join(chosen))
    return chosen


def reference_choice(model_id: str) -> tuple[str, ...]:
    """The analysis that produces recommendations: FP32, on a validated GPU or the CPU (D12)."""
    return reference_providers(
        available_providers(), display_adapters(), accelerator_mode(), model_id
    )


def build_services(config: Config, secret: str) -> Services:
    repo = SqliteRepository(config.data_dir / "openbikefit.sqlite3")
    tracks = ParquetTrackStore(config.data_dir / "tracks")
    videos = FileVideoStore(config.data_dir / "videos")
    profiles = ProfileCatalog(config.data_dir / "profiles")
    registry = (
        ModelRegistry(config.manifest, config.models_dir) if config.manifest.is_file() else None
    )
    events: Hub[EventMessage] = Hub()
    preview: Hub[bytes] = Hub(PREVIEW_QUEUE_SIZE)

    turns = GpuTurns()

    def make_reference(providers: tuple[str, ...]) -> PoseFrameProcessor:
        if config.simulated:
            return SimulatedPoseProcessor()
        if registry is None:
            raise NotFoundError("model manifest not found")
        threads = reference_cpu_threads(os.cpu_count(), CPU_THREADS)
        log.info("reference analysis on %s, %d CPU thread(s)", ", ".join(providers), threads)
        maker = turns.sessions(partial(make_session, threads=threads), analysis=True)
        return build_processor(
            registry, config.model_id, providers, detect_every=1, session_maker=maker
        )

    def make_live() -> PoseFrameProcessor:
        if config.simulated:
            return SimulatedPoseProcessor()
        if registry is None:
            raise NotFoundError("model manifest not found")
        maker = turns.sessions(make_session, analysis=False)
        return build_processor(
            registry, config.model_id, preferred=live_choice(), session_maker=maker
        )

    reference = ReferenceProcessors(
        make_reference,
        lambda: reference_choice(config.model_id),
        CrashMarker(config.data_dir / CRASH_MARKER_FILE, lambda: datetime.now(UTC)),
    )
    live = LazyProcessor(make_live)

    def acceleration() -> AccelerationOut:
        status = reference.status()
        mode = accelerator_mode()
        return AccelerationOut(
            mode=mode,
            live=list(live_providers(available_providers(), display_adapters(), mode)),
            analysis=status.provider,
            degraded=status.degraded,
            crashed_provider=status.crashed.provider if status.crashed else None,
        )

    pairing: PairingService | None = None
    if config.simulated:
        pairing = SimulatedPairing()
    elif config.pairing is not None:
        pairing = WebRtcPairing(config.pairing)

    def open_live(name: str) -> FrameSource:
        if name == "phone":
            if pairing is None:
                raise NotFoundError("phone pairing is not configured")
            return pairing.source()
        if name == "synthetic":
            return SyntheticSource()
        if name.startswith("webcam:"):
            return WebcamSource(int(name.split(":", 1)[1]))
        raise NotFoundError(f"unknown live source {name!r}")

    playback = PlaybackMaker(
        repo,
        videos,
        VideoFileSource,
        lambda fmt: open_playback_encoder(config.data_dir / "recordings", fmt),
    )

    def prepare_playback() -> PreparePlayback:
        return PreparePlayback(
            repo,
            videos,
            tracks,
            VideoFileSource,
            reference.get,
            playback,
            fallback=reference.fallback,
            guard=reference.guard,
        )

    def analyze() -> AnalyzeVideo:
        return AnalyzeVideo(
            repository=repo,
            videos=videos,
            tracks=tracks,
            open_source=VideoFileSource,
            processor=reference.get(),
            profiles=profiles.get,
            new_id=lambda: uuid.uuid4().hex,
            now=lambda: datetime.now(UTC),
            fallback=reference.fallback,
            guard=reference.guard,
        )

    installer: ModelInstaller | None = None
    simulated_installed: set[str] = set()
    if registry is not None:
        install = simulated_install(simulated_installed) if config.simulated else registry.install
        installer = ModelInstaller(install, events)

    def model_list() -> list[ModelOut]:
        if registry is None:
            return []

        def installed(model_id: str) -> bool:
            if config.simulated:
                return model_id in simulated_installed
            return registry is not None and registry.is_installed(model_id)

        return [
            ModelOut(
                id=e.id,
                runtime=e.runtime,
                installed=installed(e.id),
                heel_toe=e.heel_toe,
                weights_license=e.weights_license,
                download_bytes=e.download_bytes,
                training_data_caveat=e.training_data_caveat,
                supported=e.runtime in SUPPORTED_RUNTIMES,
                default=e.id == config.model_id,
                installing=installer is not None and installer.installing(e.id),
                install_progress=installer.progress(e.id) if installer else None,
                install_error=installer.error(e.id) if installer else None,
            )
            for e in registry.entries()
        ]

    def video_path(capture_id: str) -> Path | None:
        capture = repo.get_capture(capture_id)
        if capture.video_id is None:
            return None
        path = videos.path(repo.get_video(capture.video_id))
        return path if path.is_file() else None

    def playback_path(capture_id: str) -> Path | None:
        copy = repo.get_playback(capture_id)
        if copy is None:
            return None
        path = videos.path(repo.get_video(copy.video_id))
        return path if path.is_file() else None

    def new_id() -> str:
        return uuid.uuid4().hex

    def now() -> datetime:
        return datetime.now(UTC)

    sessions = SessionQueries(repo, tracks)
    jobs = JobManager(analyze, events, prepare=prepare_playback)
    recordings = RecordingPorts(
        new_recorder=lambda info: OpenCvRecorder(config.data_dir / "recordings", info),
        submit=lambda request: jobs.submit(request).id,
        discard=discard_recording,
    )
    return Services(
        secret=secret,
        version=VersionInfo(
            engine=__version__,
            protocol=PROTOCOL_VERSION,
            algorithm=ALGORITHM_VERSION,
            python=platform.python_version(),
            onnxruntime=str(ort.__version__),  # pyright: ignore[reportUnknownArgumentType]
            providers=[str(p) for p in ort.get_available_providers()],  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
        ),
        sessions=sessions,
        editor=SessionEditor(repo),
        cleanup=SessionCleanup(repo, videos, tracks),
        bikes=BikeCatalog(repo, sessions, new_id, now),
        reanalyze=Reanalyze(repo, tracks, profiles.get, new_id, now),
        read_frame=read_frame,
        jobs=jobs,
        live=LivePreview(
            open_live,
            live.get,
            PreviewPublisher(preview, events),
            profiles.get,
            SummaryPublisher(events),
            recordings,
            shrink=shrink_for_preview,
            may_process=turns.live_may_run,
        ),
        profiles=profiles,
        advisor=FitAdvisor(repo, sessions, profiles.get),
        models=model_list,
        video_path=video_path,
        playback_path=playback_path,
        events=events,
        preview=preview,
        extra_origins=config.extra_origins,
        pairing=pairing,
        installer=installer,
        agent=agent_launch(config.data_dir),
        acceleration=acceleration,
        retry_gpu=reference.retry,
    )


def agent_launch(data_dir: Path) -> AgentOut:
    """The command an agent client runs: this Python, on the same data folder."""
    return AgentOut(
        server="openbikefit",
        command=sys.executable,
        args=["-m", "openbikefit.mcp", "--data-dir", str(data_dir)],
    )


SIMULATED_DOWNLOAD_STEPS = 30
SIMULATED_DOWNLOAD_STEP_S = 0.1


def simulated_install(installed: set[str]) -> Callable[[str, Progress], object]:
    """Simulated mode: a pretend download, so the first launch can be tried without a network."""

    def install(model_id: str, progress: Progress) -> object:
        for step in range(1, SIMULATED_DOWNLOAD_STEPS + 1):
            time.sleep(SIMULATED_DOWNLOAD_STEP_S)
            progress(step, SIMULATED_DOWNLOAD_STEPS)
        installed.add(model_id)
        return None

    return install


def bind_loopback(port: int = 0) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((LOOPBACK, port))
    sock.listen(128)
    return sock


LOG_FILE = Path("logs") / "engine.log"
LOG_MAX_BYTES = 1_000_000
LOG_BACKUPS = 3
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def log_to_file(data_dir: Path) -> Path:
    """Also write the engine's log under ``data_dir`` (the installed app has no console).

    Numbers and states only: no image ever goes to the log. It stays on this computer.
    """
    path = data_dir / LOG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    logging.getLogger().addHandler(handler)
    return path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="openbikefit-engine")
    parser.add_argument("--port", type=int, default=0, help="0 = any free port (default)")
    parser.add_argument(
        "--simulated",
        "--fake-camera",
        action="store_true",
        help="synthetic camera and simulated poses (no model needed)",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument(
        "--allow-origin",
        action="append",
        default=[],
        help="extra allowed Origin (development only)",
    )
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=args.log_level,
        stream=sys.stderr,
        format=LOG_FORMAT,
    )
    base = Config.default(args.simulated)
    config = Config(
        data_dir=args.data_dir or base.data_dir,
        models_dir=base.models_dir if args.data_dir is None else args.data_dir / "models",
        manifest=base.manifest,
        model_id=args.model,
        simulated=args.simulated,
        extra_origins=frozenset(args.allow_origin),
        pairing=base.pairing,
    )
    try:
        log_to_file(config.data_dir)
    except OSError as e:
        log.warning("no log file: %s", e)
    secret = os.environ.get(SECRET_ENV) or new_secret()
    services = build_services(config, secret)
    app = create_app(services)

    sock = bind_loopback(args.port)
    port = sock.getsockname()[1]
    ready: dict[str, object] = {
        "event": "ready",
        "port": port,
        "version": __version__,
        "protocol": PROTOCOL_VERSION,
    }
    if SECRET_ENV not in os.environ:
        ready["secret"] = secret  # standalone development run: nobody else knows it
    print(json.dumps(ready), flush=True)
    log.info("engine listening on %s:%d (data in %s)", LOOPBACK, port, config.data_dir)
    server = uvicorn.Server(uvicorn.Config(app, log_level=args.log_level.lower(), access_log=False))
    server.run(sockets=[sock])


def build_consultation(data_dir: Path) -> Consultation:
    """What an AI agent may read through MCP: sessions, questionnaire, advice, knowledge."""
    repo = SqliteRepository(data_dir / "openbikefit.sqlite3")
    sessions = SessionQueries(repo, ParquetTrackStore(data_dir / "tracks"))
    profiles = ProfileCatalog(data_dir / "profiles")

    def new_id() -> str:
        return uuid.uuid4().hex

    def now() -> datetime:
        return datetime.now(UTC)

    return Consultation(
        sessions=sessions,
        advisor=FitAdvisor(repo, sessions, profiles.get),
        bikes=BikeCatalog(repo, sessions, new_id, now),
        profiles=profiles.all,
        literature=read_literature(),
    )


def mcp_main(argv: list[str] | None = None) -> None:
    """``python -m openbikefit.mcp``: the MCP server an agent client launches (stdio).

    It reads the same data folder as the application; the application need not be running.
    stdout carries the protocol, so logs go to stderr.
    """
    parser = argparse.ArgumentParser(prog="openbikefit-mcp")
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--log-level", default="WARNING")
    args = parser.parse_args(argv)
    logging.basicConfig(level=args.log_level, stream=sys.stderr)
    data_dir: Path = args.data_dir or Config.default().data_dir
    create_server(build_consultation(data_dir)).run("stdio")
