"""Playback copies: the video the interface replays with the skeleton drawn over it (issue #42).

The stored video keeps what the camera delivered: a phone held sideways gives frames on their
side, in a codec the webview may not play (live recordings are MPEG-4 part 2). The keypoints
are in the upright, levelled image. The copy is made upright and levelled exactly like the
keypoints, one frame per source frame at a constant rate, and remembers the source timestamp
of each of its frames: frame k of the copy shows the track's row taken at ``ts[k]``.

The original video stays the source of every new analysis (ARCHITECTURE.md D10).
"""

from __future__ import annotations

import itertools
import logging
import math
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from openbikefit.application.pipeline import FrameResult, PipelineStep
from openbikefit.application.ports import (
    FrameSource,
    PlaybackEncoder,
    PlaybackFormat,
    PoseFrameProcessor,
    SessionRepository,
    TrackStore,
    VideoStore,
)
from openbikefit.application.use_cases.fallback import ProcessorChoice, RunGuard, no_guard
from openbikefit.domain.entities import Capture, Playback
from openbikefit.domain.errors import ConflictError, InsufficientDataError, NotFoundError
from openbikefit.domain.kinematics import Track
from openbikefit.domain.orientation import (
    MIN_CONF,
    align_tolerance_px,
    estimate_roll_deg,
    playback_matrix,
    snap_roll,
    upright_size,
)

log = logging.getLogger(__name__)

ProgressCallback = Callable[[float], None]

PLAYBACK_MAX_SIDE = 960  # pixels, long side of the copy: enough to follow the joints
DEFAULT_FPS = 30.0
MIN_FPS = 1.0
MAX_FPS = 240.0  # phone slow motion
ORIENT_FRAMES = 15  # frames detected again to find the turn of a capture that did not store it
TS_DECIMALS = 6  # timestamps equal to the microsecond are the same frame
PROGRESS_EVERY_FRAMES = 15
FIND_ORIENTATION_SHARE = 0.1  # of a preparation's progress, the rest is the copy


def playback_size(width: int, height: int, max_side: int = PLAYBACK_MAX_SIDE) -> tuple[int, int]:
    """Size of the copy of an upright ``width``×``height`` image: even, long side capped."""
    s = min(1.0, max_side / max(width, height))
    return max(2, round(width * s / 2) * 2), max(2, round(height * s / 2) * 2)


def playback_fps(ts: Sequence[float], nominal: float) -> float:
    """Constant rate of the copy: the median rate of the timestamps, else the nominal one."""
    steps = [b - a for a, b in itertools.pairwise(ts) if b > a]
    rate = 1.0 / statistics.median(steps) if steps else nominal
    if not (math.isfinite(rate) and rate > 0):
        rate = DEFAULT_FPS
    return float(min(MAX_FPS, max(MIN_FPS, round(rate))))


def _key(ts: float) -> float:
    return round(ts, TS_DECIMALS)


def frame_timestamps(file_ts: Sequence[float], track_ts: Sequence[float]) -> tuple[float, ...]:
    """Timestamp of each frame of a stored video, on the clock of its keypoint track.

    For captures whose source timestamps were not kept with the video:

    - imported files: the track was measured on the file's own timestamps, all found in it;
    - live recordings: the file has a nominal frame rate, the track the phone's clock. When
      every frame had a pose, row i is frame i.

    Anything else cannot be matched frame by frame (a time base drifting over the clip would
    slowly lose sync), and raises :class:`InsufficientDataError`.
    """
    known = {_key(t) for t in file_ts}
    if all(_key(t) in known for t in track_ts):
        return tuple(float(t) for t in file_ts)
    if len(file_ts) == len(track_ts):
        return tuple(float(t) for t in track_ts)
    raise InsufficientDataError("the video's frames cannot be matched with its keypoint track")


class PlaybackMaker:
    """Writes a capture's playback copy and records it."""

    def __init__(
        self,
        repository: SessionRepository,
        videos: VideoStore,
        open_source: Callable[[Path], FrameSource],
        open_encoder: Callable[[PlaybackFormat], PlaybackEncoder],
        max_side: int = PLAYBACK_MAX_SIDE,
    ) -> None:
        self._repo = repository
        self._videos = videos
        self._open_source = open_source
        self._open_encoder = open_encoder
        self._max_side = max_side

    def make(
        self,
        capture: Capture,
        video_path: Path,
        timestamps: Sequence[float] | None = None,
        progress: ProgressCallback | None = None,
    ) -> Playback:
        """The copy of ``video_path``, oriented as ``capture.camera`` says.

        ``timestamps`` gives each frame's time on the track's clock (live recordings); None
        takes the file's own timestamps, as the analysis did.
        """
        camera = capture.camera
        if camera.turns is None or camera.roll_deg is None:
            raise InsufficientDataError("the orientation of this capture's video is unknown")
        source = self._open_source(video_path)
        try:
            path, fps, ts = self._encode(source, capture, timestamps, progress)
        finally:
            source.close()
        try:
            self._repo.get_capture(capture.id)  # deleted meanwhile: nothing to keep
            video = self._videos.import_file(path)
        finally:
            path.unlink(missing_ok=True)
        self._repo.add_video(video)
        playback = Playback(video_id=video.id, fps=fps, ts=ts)
        self._repo.set_playback(capture.id, playback)
        log.info("playback copy of capture %s: %d frames at %.0f fps", capture.id, len(ts), fps)
        return playback

    def _encode(
        self,
        source: FrameSource,
        capture: Capture,
        timestamps: Sequence[float] | None,
        progress: ProgressCallback | None,
    ) -> tuple[Path, float, tuple[float, ...]]:
        camera = capture.camera
        turns, roll = camera.turns or 0, camera.roll_deg or 0.0
        info = source.info
        raw = (info.width, info.height)
        if upright_size(*raw, turns) != (camera.width, camera.height):
            raise InsufficientDataError("the video does not match its keypoint track")
        fps = playback_fps(timestamps or (), info.fps)
        fmt = PlaybackFormat(*playback_size(camera.width, camera.height, self._max_side), fps)
        matrix = playback_matrix(*raw, turns, roll, fmt.width, fmt.height)
        total = len(timestamps) if timestamps is not None else info.frame_count
        encoder = self._open_encoder(fmt)
        try:
            ts = self._write(source, encoder, matrix, raw, timestamps, total, progress)
            path = encoder.finish()
        except BaseException:
            encoder.abort()
            raise
        return path, fps, ts

    @staticmethod
    def _write(
        source: FrameSource,
        encoder: PlaybackEncoder,
        matrix: NDArray[np.float64],
        raw: tuple[int, int],
        timestamps: Sequence[float] | None,
        total: int | None,
        progress: ProgressCallback | None,
    ) -> tuple[float, ...]:
        out: list[float] = []
        last = float("-inf")
        for i, frame in enumerate(source.frames()):
            if timestamps is not None and i >= len(timestamps):
                break
            ts = frame.ts_source if timestamps is None else timestamps[i]
            # Same rule as the analysis: duplicate or out-of-order timestamps are left out.
            if ts <= last or (frame.width, frame.height) != raw:
                continue
            encoder.write(frame.image, matrix)
            out.append(ts)
            last = ts
            if progress and total and i % PROGRESS_EVERY_FRAMES == 0:
                progress(min(0.99, i / total))
        if not out:
            raise InsufficientDataError("the video has no frame to replay")
        return tuple(out)


@dataclass(frozen=True, slots=True)
class _Detections:
    """What the first frames of a video show, detected again without levelling."""

    file_ts: list[float]
    results: list[tuple[int, FrameResult]]
    turns: int


class PreparePlayback:
    """Make the playback copy of a capture that has none (captures from before #42, retries).

    Captures analysed since #42 stored how their video was put upright: the copy is exact.
    Older ones did not: the quarter turns are found again on the first frames, and the roll by
    aligning those detections with the stored (levelled) track; a poor match is refused.
    """

    def __init__(
        self,
        repository: SessionRepository,
        videos: VideoStore,
        tracks: TrackStore,
        open_source: Callable[[Path], FrameSource],
        processor: Callable[[], PoseFrameProcessor],
        maker: PlaybackMaker,
        clock: Callable[[], float] = time.monotonic,
        fallback: Callable[[], PoseFrameProcessor] | None = None,
        guard: RunGuard = no_guard,
    ) -> None:
        self._repo = repository
        self._videos = videos
        self._tracks = tracks
        self._open_source = open_source
        self._choice = ProcessorChoice(processor, fallback, guard)
        self._maker = maker
        self._clock = clock

    def check(self, capture_id: str) -> Capture:
        """The capture, if a copy can be prepared for it; raises otherwise."""
        capture = self._repo.get_capture(capture_id)
        if capture.video_id is None:
            raise NotFoundError(f"capture {capture_id} has no stored video")
        if self._repo.get_playback(capture_id) is not None:
            raise ConflictError(f"capture {capture_id} already has a playback video")
        if not self._repo.list_tracks(capture_id):
            raise NotFoundError(f"capture {capture_id} has no keypoint track")
        return capture

    def execute(self, capture_id: str, progress: ProgressCallback | None = None) -> Capture:
        capture = self.check(capture_id)
        video_id = capture.video_id
        if video_id is None:  # checked above; keeps the type checker informed
            raise NotFoundError(f"capture {capture_id} has no stored video")
        path = self._videos.path(self._repo.get_video(video_id))
        if not path.is_file():
            raise NotFoundError(f"the video of capture {capture_id} is missing")
        track = self._tracks.read(self._repo.list_tracks(capture_id)[-1].id)
        detections = self._detect(path, capture.camera.turns is None)
        timestamps = frame_timestamps(detections.file_ts, [float(t) for t in track.ts])
        if capture.camera.turns is None or capture.camera.roll_deg is None:
            turns, roll = self._orientation(capture, detections, timestamps, track)
            camera = replace(capture.camera, turns=turns, roll_deg=roll)
            self._repo.set_capture_camera(capture.id, camera)
            capture = replace(capture, camera=camera)
            log.info(
                "capture %s: %d quarter turn(s), %.1f° roll found again", capture.id, turns, roll
            )
        if progress:
            progress(FIND_ORIENTATION_SHARE)

        def copy_progress(p: float) -> None:
            if progress:
                progress(FIND_ORIENTATION_SHARE + (1.0 - FIND_ORIENTATION_SHARE) * p)

        self._maker.make(capture, path, timestamps, copy_progress)
        return capture

    def after_analysis(
        self,
        capture_id: str,
        timestamps: Sequence[float] | None,
        progress: ProgressCallback | None = None,
    ) -> Capture:
        """The copy of a capture just analysed: its orientation and timestamps are known."""
        capture = self.check(capture_id)
        path = self._videos.path(self._repo.get_video(capture.video_id or ""))
        self._maker.make(capture, path, timestamps, progress)
        return capture

    def _detect(self, path: Path, find_turns: bool) -> _Detections:
        """Every frame's file timestamp; with ``find_turns``, the first frames detected again."""
        if not find_turns:
            return self._detect_with(path, None)
        return self._choice.run(lambda processor: self._detect_with(path, processor))

    def _detect_with(self, path: Path, processor: PoseFrameProcessor | None) -> _Detections:
        step = PipelineStep(processor, live_filter=False) if processor is not None else None
        if step is not None:
            step.reset()
        file_ts: list[float] = []
        results: list[tuple[int, FrameResult]] = []
        source = self._open_source(path)
        try:
            for i, frame in enumerate(source.frames()):
                file_ts.append(frame.ts_source)
                if step is not None and i < ORIENT_FRAMES:
                    results.append((i, step.process(frame, self._clock())))
        finally:
            source.close()
        return _Detections(file_ts, results, step.turns if step is not None else 0)

    @staticmethod
    def _orientation(
        capture: Capture, detections: _Detections, timestamps: Sequence[float], track: Track
    ) -> tuple[int, float]:
        camera = capture.camera
        turns = detections.turns
        rows = {_key(float(t)): i for i, t in enumerate(track.ts)}
        detected: list[NDArray[np.float64]] = []
        stored: list[NDArray[np.float64]] = []
        weights: list[NDArray[np.float64]] = []
        for i, result in detections.results:
            row = rows.get(_key(timestamps[i])) if i < len(timestamps) else None
            if result.pose is None or result.turns != turns or row is None:
                continue
            if (result.width, result.height) != (camera.width, camera.height):
                raise InsufficientDataError("the video does not match its keypoint track")
            conf = np.minimum(result.pose.conf, track.conf[row])
            detected.append(result.pose.xy)
            stored.append(track.xy[row])
            weights.append(np.where(conf >= MIN_CONF, conf, 0.0))
        if not detected:
            raise InsufficientDataError("no rider found again in the video's first frames")
        roll, rms = estimate_roll_deg(
            np.concatenate(detected),
            np.concatenate(stored),
            np.concatenate(weights),
            (camera.width / 2.0, camera.height / 2.0),
        )
        if rms > align_tolerance_px(camera.width, camera.height):
            raise InsufficientDataError("the video does not match its keypoint track")
        return turns, snap_roll(roll)
