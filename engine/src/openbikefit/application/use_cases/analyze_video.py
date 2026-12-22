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
    SessionRepository,
    TrackStore,
    VideoStore,
)
from openbikefit.application.serialization import analysis_to_dict
from openbikefit.domain.analysis import AnalysisResult, analyze
from openbikefit.domain.camera import CameraSetup, Intrinsics, Scale
from openbikefit.domain.entities import (
    AnalysisRecord,
    Capture,
    KeypointTrackRef,
    Session,
    TrackKey,
    View,
)
from openbikefit.domain.errors import InsufficientDataError
from openbikefit.domain.fit import Profile
from openbikefit.domain.kinematics import Track
from openbikefit.domain.skeleton import Pose, Side

log = logging.getLogger(__name__)

ProgressCallback = Callable[[float], None]
PROGRESS_EVERY_FRAMES = 15


@dataclass(frozen=True, slots=True)
class AnalyzeVideoRequest:
    video_path: Path
    view: View = View.LEFT
    profile_id: str = "road-endurance"
    side: Side | None = None
    mm_per_px: float | None = None
    intrinsics: Intrinsics | None = None
    session_id: str | None = None  # None = new session
    revision_id: str | None = None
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
    ) -> None:
        self._repo = repository
        self._videos = videos
        self._tracks = tracks
        self._open_source = open_source
        self._processor = processor
        self._profiles = profiles
        self._new_id = new_id
        self._now = now
        self._clock = clock

    def execute(
        self, request: AnalyzeVideoRequest, progress: ProgressCallback | None = None
    ) -> AnalyzeVideoResponse:
        profile = self._profiles(request.profile_id)
        if request.session_id is not None:
            self._repo.get_session(request.session_id)
        if request.revision_id is not None:
            self._repo.get_revision(request.revision_id)
        video = self._videos.import_file(request.video_path)
        if request.delete_source:
            request.video_path.unlink(missing_ok=True)
        self._repo.add_video(video)
        stored_path = self._videos.path(video)

        source = self._open_source(stored_path)
        try:
            info = source.info
            track, (width, height) = self._run(source, request, progress)
        finally:
            source.close()
        if len(track) == 0:
            raise InsufficientDataError("no rider was detected in the video")

        session_id = request.session_id or self._new_session(request.revision_id)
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
            ),
            created_at=self._now(),
            video_id=video.id if request.keep_video else None,
        )
        self._repo.add_capture(capture)

        track_ref = self._store_track(capture.id, track, request)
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
        if progress:
            progress(1.0)
        log.info(
            "analysed %s: %d frames, %d strokes",
            request.video_path.name,
            len(track),
            result.strokes,
        )
        return AnalyzeVideoResponse(session_id, capture.id, track_ref.id, analysis.id, result)

    def _new_session(self, revision_id: str | None) -> str:
        session = Session(id=self._new_id(), created_at=self._now(), revision_id=revision_id)
        self._repo.add_session(session)
        return session.id

    def _run(
        self, source: FrameSource, request: AnalyzeVideoRequest, progress: ProgressCallback | None
    ) -> tuple[Track, tuple[int, int]]:
        """Keypoints of every frame, and the size of the upright image they refer to."""
        step = PipelineStep(self._processor, request.intrinsics, request.side, live_filter=False)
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
            if progress and total and i % PROGRESS_EVERY_FRAMES == 0:
                progress(min(0.99, i / total))
        log_orientation(step)
        return Track.from_poses(ts, poses), size

    def _store_track(
        self, capture_id: str, track: Track, request: AnalyzeVideoRequest
    ) -> KeypointTrackRef:
        info = self._processor.info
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
