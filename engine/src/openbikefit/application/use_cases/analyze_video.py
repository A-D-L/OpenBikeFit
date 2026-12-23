"""Import a profile video and measure it (issue #8, the M1 walking skeleton).

Recording mode (ARCHITECTURE.md D11-D12): every frame is analysed, nothing is dropped, and the
result comes with a confidence index. The track is stored immutably, the analysis references it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from openbikefit.application.pipeline import PipelineStep
from openbikefit.application.ports import (
    FrameSource,
    PoseFrameProcessor,
    ProcessorInfo,
    SessionRepository,
    SourceInfo,
    TrackStore,
    VideoStore,
)
from openbikefit.application.serialization import analysis_to_dict
from openbikefit.application.use_cases.fallback import ProcessorChoice, RunGuard, no_guard
from openbikefit.application.use_cases.playback import PlaybackMaker
from openbikefit.application.use_cases.sessions import previous_settings
from openbikefit.domain.analysis import AnalysisResult, analyze
from openbikefit.domain.camera import CameraSetup, Intrinsics, Scale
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
    DomainError,
    InsufficientDataError,
    NotFoundError,
)
from openbikefit.domain.fit import Profile
from openbikefit.domain.kinematics import Track
from openbikefit.domain.skeleton import Pose, Side

log = logging.getLogger(__name__)

ProgressCallback = Callable[[float], None]
ANALYSIS_SHARE = 0.85  # of the progress when a playback copy follows the analysis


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


@dataclass(frozen=True, slots=True)
class AnalyzeVideoRequest:
    video_path: Path
    view: View = View.LEFT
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
        playback: PlaybackMaker | None = None,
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
        self._playback = playback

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

        copy = self._playback is not None and request.keep_video and request.intrinsics is None
        measure_progress = _scaled(progress, 0.0, ANALYSIS_SHARE, copy)

        def measure(processor: PoseFrameProcessor) -> _Measured:
            # The stored copy, read again from the start after a GPU failure: the imported
            # file may already be gone (delete_source).
            source = self._open_source(stored_path)
            try:
                return self._run(processor, source, request, measure_progress)
            finally:
                source.close()

        def restarting() -> None:
            if measure_progress:
                measure_progress(0.0)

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

        session_id = request.session_id or self._new_session(request)
        scale = Scale(request.mm_per_px) if request.mm_per_px else None
        capture = Capture(
            id=self._new_id(),
            session_id=session_id,
            view=request.view,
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

        track_ref = self._store_track(capture.id, track, request, measured.processor)
        result = analyze(track, profile, height, scale, request.side)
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
        elif copy:
            self._make_playback(capture, stored_path, request, progress)
        if progress:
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

    def _make_playback(
        self,
        capture: Capture,
        video_path: Path,
        request: AnalyzeVideoRequest,
        progress: ProgressCallback | None,
    ) -> None:
        """The copy the interface replays; without it the analysis still stands (#42)."""
        if self._playback is None:
            return
        try:
            self._playback.make(
                capture,
                video_path,
                request.timestamps,
                _scaled(progress, ANALYSIS_SHARE, 1.0, True),
            )
        except (OSError, ValueError, DomainError) as e:
            log.warning("no playback copy for capture %s: %s", capture.id, e)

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
        source: FrameSource,
        request: AnalyzeVideoRequest,
        progress: ProgressCallback | None,
    ) -> _Measured:
        """Keypoints of every frame, and the upright image they refer to."""
        step = PipelineStep(processor, request.intrinsics, request.side, live_filter=False)
        step.reset()
        total = source.info.frame_count
        ts: list[float] = []
        poses: list[Pose] = []
        last_ts = float("-inf")
        size = (source.info.width, source.info.height)
        stamps = request.timestamps
        for i, raw in enumerate(source.frames()):
            if stamps is not None and i >= len(stamps):
                break
            frame = raw if stamps is None else replace(raw, ts_source=stamps[i])
            if request.camera_up is not None:
                frame = replace(frame, up=request.camera_up)
            result = step.process(frame, self._clock())
            size = (result.width, result.height)
            # Duplicate or out-of-order timestamps happen in phone videos: keep the first.
            if result.pose is not None and frame.ts_source > last_ts:
                ts.append(frame.ts_source)
                poses.append(result.pose)
                last_ts = frame.ts_source
            if progress:  # every frame: a pause or a stop must not wait for several slow ones
                progress(min(0.99, i / total) if total else 0.0)
        log_orientation(step)
        return _Measured(
            Track.from_poses(ts, poses),
            *size,
            step.turns,
            step.roll_deg,
            source.info,
            processor.info,
        )

    def _store_track(
        self, capture_id: str, track: Track, request: AnalyzeVideoRequest, info: ProcessorInfo
    ) -> KeypointTrackRef:
        params = json.dumps(
            {"side": request.side, "intrinsics": repr(request.intrinsics)}, sort_keys=True
        )
        key = TrackKey(
            capture_id=capture_id,
            model_id=info.model_id,
            model_sha256=info.model_sha256,
            provider=info.provider,
            precision=info.precision,
            params_hash=hashlib.sha256(params.encode()).hexdigest()[:16],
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
            },
        )
        self._repo.add_track(ref)
        return ref


def _scaled(
    progress: ProgressCallback | None, start: float, end: float, enabled: bool
) -> ProgressCallback | None:
    """``progress`` with its 0-1 range mapped to ``start``-``end`` (unchanged if not enabled)."""
    if progress is None or not enabled:
        return progress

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
