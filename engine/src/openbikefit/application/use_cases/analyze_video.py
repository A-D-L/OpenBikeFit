"""Import a profile video and measure it (issue #8, the M1 walking skeleton).

Recording mode (ARCHITECTURE.md D11-D12): every frame is analysed, nothing is dropped, and the
result comes with a confidence index. The track is stored immutably, the analysis references it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from openbikefit.application.crop_planning import PlannedProcessor, plan_recording
from openbikefit.application.pipeline import PipelineStep
from openbikefit.application.ports import (
    Frame,
    FrameSource,
    PoseFrameProcessor,
    ProcessorInfo,
    RiderLocator,
    SessionRepository,
    SourceInfo,
    TrackStore,
    VideoStore,
)
from openbikefit.application.prefetch import prefetch
from openbikefit.application.serialization import analysis_to_dict
from openbikefit.application.use_cases.fallback import ProcessorChoice, RunGuard, no_guard
from openbikefit.application.use_cases.sessions import previous_settings
from openbikefit.domain.analysis import AnalysisResult, analyze
from openbikefit.domain.camera import CameraSetup, Intrinsics, Scale
from openbikefit.domain.crop import CropMethod
from openbikefit.domain.entities import (
    AnalysisRecord,
    Capture,
    KeypointTrackRef,
    Session,
    TrackKey,
    Video,
    View,
    validate_settings,
)
from openbikefit.domain.errors import (
    CancelledByRiderError,
    InsufficientDataError,
    NotFoundError,
)
from openbikefit.domain.fit import Profile
from openbikefit.domain.kinematics import Track, filmed_side
from openbikefit.domain.skeleton import Pose, Side

log = logging.getLogger(__name__)

ProgressCallback = Callable[[float], None]
PLANNING_SHARE = 0.25  # of the progress: orientation and crops, then the poses


@dataclass(frozen=True, slots=True)
class _Measured:
    """Keypoints of every frame, how the frames were put upright, and what measured them."""

    track: Track
    width: int  # of the upright image
    height: int
    turns: int
    roll_deg: float
    source: SourceInfo
    processor: ProcessorInfo  # the one that produced the track (the CPU after a GPU failure)
    crop: CropMethod


@dataclass(frozen=True, slots=True)
class AnalyzeVideoRequest:
    video_path: Path
    view: View | None = View.LEFT  # None: a side view, left or right found on the rider
    profile_id: str = "road-endurance"
    side: Side | None = None
    mm_per_px: float | None = None
    intrinsics: Intrinsics | None = None
    session_id: str | None = None  # None = new session
    # The new session (an analysis) is added to this bike, with ``settings`` or, when None,
    # those of the bike's previous analysis. Both are ignored when adding to a session.
    bike_id: str | None = None
    settings: dict[str, float] | None = None
    keep_video: bool = True
    # Live recordings: the source timestamps of each frame (a video file only keeps a nominal
    # frame rate), and the temporary file to remove once stored.
    timestamps: tuple[float, ...] | None = None
    # Live recordings from a phone: its vertical (accelerometer) in the video's pixel axes.
    camera_up: tuple[float, float] | None = None
    delete_source: bool = False


@dataclass(frozen=True, slots=True)
class AnalyzeVideoResponse:
    session_id: str
    capture_id: str
    track_id: str
    analysis_id: str
    result: AnalysisResult


class AnalyzeVideo:
    def __init__(
        self,
        repository: SessionRepository,
        videos: VideoStore,
        tracks: TrackStore,
        open_source: Callable[[Path], FrameSource],
        processor: PoseFrameProcessor,
        profiles: Callable[[str], Profile],
        new_id: Callable[[], str],
        now: Callable[[], datetime],
        clock: Callable[[], float] = time.monotonic,
        fallback: Callable[[], PoseFrameProcessor] | None = None,
        guard: RunGuard = no_guard,
    ) -> None:
        """``fallback``: the CPU processor to start again on if ``processor``'s GPU fails."""
        self._repo = repository
        self._videos = videos
        self._tracks = tracks
        self._open_source = open_source
        self._choice = ProcessorChoice(lambda: processor, fallback, guard)
        self._profiles = profiles
        self._new_id = new_id
        self._now = now
        self._clock = clock

    def execute(
        self, request: AnalyzeVideoRequest, progress: ProgressCallback | None = None
    ) -> AnalyzeVideoResponse:
        """``progress`` is called between two frames: it may wait (pause) or raise a
        :class:`StoppedError`, which ends the analysis before anything of it is stored."""
        profile = self._profiles(request.profile_id)
        if request.session_id is not None:
            self._repo.get_session(request.session_id)
        if request.bike_id is not None:
            self._repo.get_bike(request.bike_id)
        if request.settings is not None:
            validate_settings(request.settings)
        video = self._videos.import_file(request.video_path)
        if request.delete_source:
            request.video_path.unlink(missing_ok=True)
        already_stored = self._is_stored(video)
        self._repo.add_video(video)
        stored_path = self._videos.path(video)

        progress = progress or _no_progress

        def measure(processor: PoseFrameProcessor) -> _Measured:
            # The stored copy, read again from the start after a GPU failure: the imported
            # file may already be gone (delete_source).
            return self._run(processor, stored_path, request, progress)

        def restarting() -> None:
            progress(0.0)

        try:
            measured = self._choice.run(measure, restarting)
        except CancelledByRiderError:
            if not already_stored:  # the same file may belong to an earlier analysis
                self._videos.delete(video)
                self._repo.delete_video(video.id)
            raise
        info = measured.source
        track, width, height = measured.track, measured.width, measured.height
        if len(track) == 0:
            raise InsufficientDataError("no rider was detected in the video")

        side = request.side or filmed_side(track)
        view = request.view or View(side)
        if request.view is None:
            log.info("filmed side found on the rider: %s", side)
        session_id = request.session_id or self._new_session(request)
        scale = Scale(request.mm_per_px) if request.mm_per_px else None
        capture = Capture(
            id=self._new_id(),
            session_id=session_id,
            view=view,
            camera=CameraSetup(
                device=info.device,
                width=width,  # upright, like the keypoints (a turned phone is put upright)
                height=height,
                fps=info.fps,
                intrinsics=request.intrinsics,
                scale=scale,
                turns=measured.turns,
                roll_deg=measured.roll_deg,
            ),
            created_at=self._now(),
            video_id=video.id if request.keep_video else None,
        )
        self._repo.add_capture(capture)

        track_ref = self._store_track(capture.id, track, request, measured)
        result = analyze(track, profile, height, scale, side)
        analysis = AnalysisRecord(
            id=self._new_id(),
            track_id=track_ref.id,
            profile_id=profile.id,
            algorithm_version=result.algorithm_version,
            created_at=self._now(),
            result_json=json.dumps(analysis_to_dict(result)),
        )
        self._repo.add_analysis(analysis)
        if not request.keep_video:
            self._videos.delete(video)
            self._repo.delete_video(video.id)
        progress(1.0)
        log.info(
            "analysed %s: %d frames, %d strokes",
            request.video_path.name,
            len(track),
            result.strokes,
        )
        return AnalyzeVideoResponse(session_id, capture.id, track_ref.id, analysis.id, result)

    def _is_stored(self, video: Video) -> bool:
        try:
            self._repo.get_video(video.id)
        except NotFoundError:
            return False
        return True

    def _new_session(self, request: AnalyzeVideoRequest) -> str:
        """A new analysis, untitled (the interface shows its date), on the requested bike."""
        settings = request.settings
        if settings is None:
            bike = request.bike_id
            settings = previous_settings(self._repo, bike) if bike is not None else {}
        session = Session(
            id=self._new_id(),
            created_at=self._now(),
            bike_id=request.bike_id,
            settings=validate_settings(settings),
        )
        self._repo.add_session(session)
        return session.id

    def _run(
        self,
        processor: PoseFrameProcessor,
        path: Path,
        request: AnalyzeVideoRequest,
        progress: ProgressCallback,
    ) -> _Measured:
        """Keypoints of every frame, and the upright image they refer to.

        A first look places the crops from a few detections (issue #64), then the pose model
        reads every frame. Without a plan, the processor detects on every frame.
        """

        def step(on: PoseFrameProcessor, turns: int | None = None) -> PipelineStep:
            made = PipelineStep(
                on, request.intrinsics, request.side, live_filter=False, known_turns=turns
            )
            made.reset()
            return made

        started = self._clock()
        plan = plan_recording(
            processor,
            step,
            lambda: self._open(path, request),
            _scaled(progress, 0.0, PLANNING_SHARE),
        )
        planned = self._clock()
        if plan is not None and isinstance(processor, RiderLocator):
            final = step(PlannedProcessor(processor, processor, plan.crops), plan.turns)
        else:
            plan, final = None, step(processor)
        source, frames = self._open(path, request)
        try:
            track, size = self._measure(
                final, source, frames, _scaled(progress, PLANNING_SHARE, 1.0)
            )
        finally:
            source.close()
        log.info(
            "keypoints of %d frames: %.1f s to find the rider (%s), %.1f s for the poses",
            len(track),
            planned - started,
            f"{plan.crops.method}, {plan.detections} detections" if plan else "no plan",
            self._clock() - planned,
        )
        log_orientation(final)
        return _Measured(
            track,
            *size,
            final.turns,
            final.roll_deg,
            source.info,
            processor.info,
            plan.crops.method if plan else CropMethod.EVERY_FRAME,
        )

    def _open(
        self, path: Path, request: AnalyzeVideoRequest
    ) -> tuple[FrameSource, Iterator[Frame]]:
        """The stored video with the recording's own timestamps and vertical."""
        source = self._open_source(path)
        stamps, up = request.timestamps, request.camera_up

        def frames() -> Iterator[Frame]:
            for i, raw in enumerate(source.frames()):
                if stamps is not None and i >= len(stamps):
                    return
                yield replace(
                    raw,
                    frame_id=i,
                    ts_source=raw.ts_source if stamps is None else stamps[i],
                    up=raw.up if up is None else up,
                )

        return source, frames()

    def _measure(
        self,
        step: PipelineStep,
        source: FrameSource,
        frames: Iterator[Frame],
        progress: ProgressCallback,
    ) -> tuple[Track, tuple[int, int]]:
        total = source.info.frame_count
        ts: list[float] = []
        poses: list[Pose] = []
        last_ts = float("-inf")
        size = (source.info.width, source.info.height)
        with closing(prefetch(frames)) as ahead:
            for i, frame in enumerate(ahead):
                result = step.process(frame, self._clock())
                size = (result.width, result.height)
                # Duplicate or out-of-order timestamps happen in phone videos: keep the first.
                if result.pose is not None and frame.ts_source > last_ts:
                    ts.append(frame.ts_source)
                    poses.append(result.pose)
                    last_ts = frame.ts_source
                # Every frame: a pause or a stop must not wait for several slow ones.
                progress(min(0.99, i / total) if total else 0.0)
        return Track.from_poses(ts, poses), size

    def _store_track(
        self, capture_id: str, track: Track, request: AnalyzeVideoRequest, measured: _Measured
    ) -> KeypointTrackRef:
        info = measured.processor
        params = json.dumps(
            {
                "side": request.side,
                "intrinsics": repr(request.intrinsics),
                "crop": measured.crop,
            },
            sort_keys=True,
        )
        key = TrackKey(
            capture_id=capture_id,
            model_id=info.model_id,
            model_sha256=info.model_sha256,
            provider=info.provider,
            precision=info.precision,
            params_hash=hashlib.sha256(params.encode()).hexdigest()[:16],
            crop=measured.crop,
        )
        existing = self._repo.find_track(key)
        if existing is not None:
            return existing
        ref = KeypointTrackRef(
            id=self._new_id(), key=key, frames=len(track), created_at=self._now()
        )
        self._tracks.write(
            ref.id,
            track,
            {
                "model_id": info.model_id,
                "model_sha256": info.model_sha256,
                "provider": info.provider,
                "precision": info.precision,
                "crop": measured.crop,
            },
        )
        self._repo.add_track(ref)
        return ref


def _no_progress(_: float) -> None:
    return None


def _scaled(progress: ProgressCallback, start: float, end: float) -> ProgressCallback:
    """``progress`` with its 0-1 range mapped to ``start``-``end``."""

    def scaled(p: float) -> None:
        progress(start + (end - start) * p)

    return scaled


def log_orientation(step: PipelineStep) -> None:
    """Whether the phone's vertical was used, and whether the rider's posture agreed (#46)."""
    overruled = step.sensor_overruled
    if overruled is not None:
        log.warning("phone vertical overruled by posture: sensor %d, kept %d", *overruled)
    if step.sensor_turns is not None:
        log.info(
            "camera vertical from the phone: %d quarter turn(s), %.1f° roll; video turned %d",
            step.sensor_turns,
            step.roll_deg,
            step.turns,
        )
    elif step.turns:
        log.info("video turned upright: %d quarter turn(s)", step.turns)
