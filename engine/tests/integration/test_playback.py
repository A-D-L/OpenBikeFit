"""Playback copies (issue #42): the video replayed with the skeleton must line up with it."""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from itertools import count
from pathlib import Path

import numpy as np
import pytest
from numpy.typing import NDArray
from openbikefit import simulation
from openbikefit.adapters.profiles.catalog import ProfileCatalog
from openbikefit.adapters.storage.files import FileVideoStore, ParquetTrackStore
from openbikefit.adapters.storage.sqlite import SqliteRepository
from openbikefit.application.ports import (
    Frame,
    FrameSource,
    PlaybackEncoder,
    PlaybackFormat,
    ProcessorInfo,
    SourceInfo,
)
from openbikefit.application.use_cases.analyze_video import AnalyzeVideo, AnalyzeVideoRequest
from openbikefit.application.use_cases.playback import (
    PlaybackMaker,
    PreparePlayback,
    frame_timestamps,
    playback_fps,
    playback_size,
)
from openbikefit.application.use_cases.sessions import SessionCleanup, SessionQueries
from openbikefit.domain.errors import ConflictError, InsufficientDataError, NotFoundError
from openbikefit.domain.orientation import (
    apply_affine,
    level_matrix,
    playback_matrix,
    rotate_image,
    rotate_points,
)
from openbikefit.domain.skeleton import ALL_KEYPOINTS, Pose, SkeletonCapabilities

pytestmark = pytest.mark.integration

W, H = 1600, 1200  # the upright scene, where the simulated rider lives
FPS = 30.0
GEOMETRY = simulation.RiderGeometry()
CAMERA_TURNS = 1  # the phone delivers the scene turned once: 1200×1600 frames on their side
PIPELINE_TURNS = 3  # quarter turns that put those frames upright
ROLL = -8.0  # the phone's tilt, as in the user's captures
FIRST_TS = 79.563  # live recordings carry the phone's clock, far from zero
FRAMES = 90


def phone_up(turns: int, roll: float) -> tuple[float, float]:
    """The vertical a phone reports for frames that need ``turns`` and ``roll`` to be level."""
    a = math.radians(90.0 - roll - turns * 90.0)
    return math.cos(a), -math.sin(a)


def scene_marker() -> NDArray[np.uint8]:
    image = np.zeros((H, W, 3), dtype=np.uint8)
    image[0, 0] = 255  # marks the upright top-left corner
    return image


def turns_of(image: NDArray[np.uint8]) -> int:
    """How the image was turned from upright, read from the marker."""
    for turns in range(4):
        if image.shape[:2] != ((H, W) if turns % 2 == 0 else (W, H)):
            continue
        x, y = rotate_points(np.array([[0.5, 0.5]]), W, H, turns)[0]
        if image[int(y), int(x), 0] == 255:
            return turns
    raise AssertionError("marker not found")


class TiltedPhone:
    """The rider seen by a phone rolled by ``roll``, wherever the image is turned.

    The pose follows the frame number (the picture), not the timestamp: re-reading a stored
    video gives the same pose for the same frame, whatever clock the timestamps are on.
    """

    def __init__(self, roll: float = ROLL, mirrored: bool = False) -> None:
        self.roll = roll
        self.mirrored = mirrored
        self.calls = 0

    @property
    def capabilities(self) -> SkeletonCapabilities:
        return ALL_KEYPOINTS

    @property
    def info(self) -> ProcessorInfo:
        return ProcessorInfo("tilted-phone", "0" * 64, "none", "fp64")

    def reset(self) -> None:
        return None

    def process(self, frame: Frame) -> Pose | None:
        self.calls += 1
        pose = simulation.pose_at(frame.frame_id / FPS, GEOMETRY, simulation.Motion())
        xy = apply_affine(pose.xy, level_matrix(W, H, -self.roll))
        if self.mirrored:
            xy = np.stack([W - xy[:, 0], xy[:, 1]], axis=1)
        return Pose(xy=rotate_points(xy, W, H, turns_of(frame.image)), conf=pose.conf)


class StoredVideo:
    """A stored video as the decoder returns it: nominal 30 fps timestamps."""

    def __init__(self, frames: int = FRAMES, camera_turns: int = CAMERA_TURNS) -> None:
        self.image = rotate_image(scene_marker(), camera_turns)
        self.count = frames

    def __call__(self, _path: Path) -> FrameSource:
        return self

    @property
    def info(self) -> SourceInfo:
        h, w = self.image.shape[:2]
        return SourceInfo(w, h, FPS, self.count, "file:mp4")

    def frames(self) -> Iterator[Frame]:
        for i in range(self.count):
            yield Frame(self.image, i / FPS, 0.0, "stored", i)

    def close(self) -> None:
        return None


class RecordingEncoder:
    """Keeps what the copy would contain."""

    def __init__(self, directory: Path, fmt: PlaybackFormat, fail: bool = False) -> None:
        if fail:
            raise OSError("no WebM encoder")
        self.directory = directory
        self.fmt = fmt
        self.matrices: list[NDArray[np.float64]] = []
        self.aborted = False

    def write(self, image: NDArray[np.uint8], matrix: NDArray[np.float64]) -> None:
        assert image.ndim == 3  # the stored frame, as decoded
        self.matrices.append(matrix)

    def finish(self) -> Path:
        path = self.directory / f"copy-{len(self.matrices)}-{id(self)}.webm"
        path.write_bytes(b"webm" + bytes(len(self.matrices)))
        return path

    def abort(self) -> None:
        self.aborted = True


class Encoders:
    def __init__(self, directory: Path, fail: bool = False) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = directory
        self.fail = fail
        self.opened: list[RecordingEncoder] = []

    def __call__(self, fmt: PlaybackFormat) -> PlaybackEncoder:
        encoder = RecordingEncoder(self.directory, fmt, self.fail)
        self.opened.append(encoder)
        return encoder


def live_stamps(n: int = FRAMES) -> tuple[float, ...]:
    """The phone's clock: starts near 80 s, frames 26 to 46 ms apart (about 30 fps)."""
    rng = np.random.default_rng(42)
    return tuple(float(t) for t in FIRST_TS + np.cumsum(rng.uniform(0.026, 0.046, n)) - 0.036)


class World:
    def __init__(self, tmp_path: Path, fail: bool = False) -> None:
        self.repo = SqliteRepository(tmp_path / "db.sqlite3")
        self.tracks = ParquetTrackStore(tmp_path / "tracks")
        self.videos = FileVideoStore(tmp_path / "videos")
        self.encoders = Encoders(tmp_path / "recordings", fail)
        self.source = StoredVideo()
        self.maker = PlaybackMaker(self.repo, self.videos, self.source, self.encoders)
        self.file = tmp_path / "live.mp4"
        self.file.write_bytes(b"raw mp4v recording")
        ids = count()
        self.new_id = lambda: f"id{next(ids)}"

    def analyze(self, copy: bool = True, **request: object) -> str:
        use_case = AnalyzeVideo(
            repository=self.repo,
            videos=self.videos,
            tracks=self.tracks,
            open_source=self.source,
            processor=TiltedPhone(),
            profiles=ProfileCatalog().get,
            new_id=self.new_id,
            now=lambda: datetime.now(UTC),
        )
        args: dict[str, object] = {
            "timestamps": live_stamps(),
            "camera_up": phone_up(PIPELINE_TURNS, ROLL),
            **request,
        }
        response = use_case.execute(AnalyzeVideoRequest(video_path=self.file, **args))  # type: ignore[arg-type]
        if copy:  # what the job queue does once the analysis is stored
            stamps = args["timestamps"]
            self.prepare().after_analysis(response.capture_id, stamps)  # type: ignore[arg-type]
        return response.capture_id

    def prepare(self, processor: TiltedPhone | None = None) -> PreparePlayback:
        phone = processor or TiltedPhone()
        return PreparePlayback(
            self.repo, self.videos, self.tracks, self.source, lambda: phone, self.maker
        )

    def forget_orientation(self, capture_id: str) -> None:
        """What a capture analysed before #42 looks like: no orientation, no copy."""
        capture = self.repo.get_capture(capture_id)
        camera = replace(capture.camera, turns=None, roll_deg=None)
        self.repo.set_capture_camera(capture_id, camera)


# --- pure helpers -----------------------------------------------------------------------------


def test_copy_size_is_even_and_capped() -> None:
    assert playback_size(1280, 720) == (960, 540)
    assert playback_size(720, 1280) == (540, 960)
    assert playback_size(640, 483) == (640, 484)
    assert playback_size(1601, 1201, max_side=800) == (800, 600)


def test_copy_rate_is_the_median_rate_of_the_timestamps() -> None:
    assert playback_fps(live_stamps(), 30.0) == 28.0  # 36 ms apart on average
    assert playback_fps([0.0, 1 / 30, 2 / 30, 3 / 30], 25.0) == 30.0
    assert playback_fps([], 25.0) == 25.0
    assert playback_fps([], 0.0) == 30.0


def test_frame_timestamps_of_an_import_are_the_file_ones() -> None:
    file_ts = [i / 30 for i in range(10)]
    assert frame_timestamps(file_ts, file_ts[2:8]) == tuple(file_ts)


def test_frame_timestamps_of_a_live_recording_with_a_pose_on_every_frame() -> None:
    file_ts = [i / 30 for i in range(5)]
    track_ts = [80.0, 80.03, 80.07, 80.1, 80.13]
    assert frame_timestamps(file_ts, track_ts) == tuple(track_ts)


def test_frame_timestamps_refuse_what_cannot_be_matched() -> None:
    """A live recording with frames without a pose: the clocks drift apart, no guessing."""
    file_ts = [i / 30 for i in range(5)]
    with pytest.raises(InsufficientDataError):
        frame_timestamps(file_ts, [80.0, 80.07, 80.1])


# --- copies made by the analysis --------------------------------------------------------------


def test_a_live_capture_gets_an_upright_levelled_copy_on_the_phone_clock(tmp_path: Path) -> None:
    world = World(tmp_path)
    capture_id = world.analyze()

    capture = world.repo.get_capture(capture_id)
    assert (capture.camera.width, capture.camera.height) == (W, H)
    assert capture.camera.turns == PIPELINE_TURNS
    assert capture.camera.roll_deg == pytest.approx(ROLL)
    (encoder,) = world.encoders.opened
    assert (encoder.fmt.width, encoder.fmt.height) == (960, 720)
    expected = playback_matrix(H, W, PIPELINE_TURNS, ROLL, 960, 720)
    assert len(encoder.matrices) == FRAMES
    for m in encoder.matrices:
        np.testing.assert_allclose(m, expected)

    playback = SessionQueries(world.repo, world.tracks).playback(capture_id)
    assert playback.ts == live_stamps()  # frame k of the copy is the track's row at ts[k]
    assert playback.fps == encoder.fmt.fps
    track = world.tracks.read(world.repo.list_tracks(capture_id)[-1].id)
    assert set(np.round(track.ts, 6)) <= set(np.round(playback.ts, 6))
    (detail,) = SessionQueries(world.repo, world.tracks).details()[0].captures
    assert detail.has_playback


def test_no_copy_without_keeping_the_video(tmp_path: Path) -> None:
    world = World(tmp_path)
    capture_id = world.analyze(copy=False, keep_video=False)
    with pytest.raises(NotFoundError):
        world.prepare().after_analysis(capture_id, live_stamps())
    assert world.encoders.opened == []
    assert world.repo.get_playback(capture_id) is None
    assert world.videos.used_bytes() == 0


def test_a_failing_copy_leaves_the_analysis(tmp_path: Path) -> None:
    world = World(tmp_path, fail=True)
    capture_id = world.analyze(copy=False)
    with pytest.raises(OSError, match="no WebM encoder"):
        world.prepare().after_analysis(capture_id, live_stamps())
    assert world.repo.get_playback(capture_id) is None
    assert world.repo.list_analyses(world.repo.list_tracks(capture_id)[-1].id)


def test_a_capture_deleted_during_its_copy_leaves_no_file(tmp_path: Path) -> None:
    world = World(tmp_path)
    capture_id = world.analyze(copy=False)
    session = world.repo.get_capture(capture_id).session_id

    def delete(_: float) -> None:
        if world.repo.list_captures(session):
            SessionCleanup(world.repo, world.videos, world.tracks).delete_session(session)

    with pytest.raises(NotFoundError):
        world.prepare().after_analysis(capture_id, live_stamps(), delete)
    assert list((tmp_path / "videos").iterdir()) == []
    assert list((tmp_path / "recordings").iterdir()) == []


def test_deleting_the_video_deletes_its_copy(tmp_path: Path) -> None:
    world = World(tmp_path)
    capture_id = world.analyze()
    cleanup = SessionCleanup(world.repo, world.videos, world.tracks)
    assert len(list((tmp_path / "videos").iterdir())) == 2  # the recording and its copy
    cleanup.delete_video(capture_id)
    assert world.repo.get_playback(capture_id) is None
    assert cleanup.disk_usage_bytes() == 0


# --- copies prepared later --------------------------------------------------------------------


def test_an_old_capture_finds_its_turn_and_roll_again(tmp_path: Path) -> None:
    world = World(tmp_path)
    capture_id = world.analyze(copy=False)
    world.forget_orientation(capture_id)
    progress: list[float] = []

    world.prepare().execute(capture_id, progress.append)

    camera = world.repo.get_capture(capture_id).camera
    assert camera.turns == PIPELINE_TURNS
    assert camera.roll_deg == pytest.approx(ROLL, abs=0.2)
    playback = world.repo.get_playback(capture_id)
    assert playback is not None
    assert playback.ts == live_stamps()  # every frame had a pose: row i is frame i
    (encoder,) = world.encoders.opened
    expected = playback_matrix(H, W, PIPELINE_TURNS, ROLL, 960, 720)
    np.testing.assert_allclose(encoder.matrices[0], expected, atol=0.5)
    assert progress == sorted(progress)


def test_a_capture_that_stored_its_orientation_needs_no_pose_model(tmp_path: Path) -> None:
    world = World(tmp_path, fail=True)
    capture_id = world.analyze(copy=False)  # the copy failed: retry it
    world.encoders.fail = False
    phone = TiltedPhone()
    world.prepare(phone).execute(capture_id)
    assert phone.calls == 0
    (encoder,) = world.encoders.opened
    np.testing.assert_allclose(
        encoder.matrices[0], playback_matrix(H, W, PIPELINE_TURNS, ROLL, 960, 720)
    )


def test_an_upright_capture_without_roll_is_not_levelled(tmp_path: Path) -> None:
    """Detection noise must not tilt the copy of a capture the pipeline never levelled."""
    world = World(tmp_path)
    world.source = StoredVideo(camera_turns=0)
    world.maker = PlaybackMaker(world.repo, world.videos, world.source, world.encoders)
    use_case_phone = TiltedPhone(roll=0.0)
    capture_id = (
        AnalyzeVideo(
            repository=world.repo,
            videos=world.videos,
            tracks=world.tracks,
            open_source=world.source,
            processor=use_case_phone,
            profiles=ProfileCatalog().get,
            new_id=world.new_id,
            now=lambda: datetime.now(UTC),
        )
        .execute(AnalyzeVideoRequest(video_path=world.file))
        .capture_id
    )
    world.forget_orientation(capture_id)

    world.prepare(TiltedPhone(roll=0.2)).execute(capture_id)  # a model a hair off
    camera = world.repo.get_capture(capture_id).camera
    assert (camera.turns, camera.roll_deg) == (0, 0.0)


def test_a_video_that_does_not_match_its_track_is_refused(tmp_path: Path) -> None:
    world = World(tmp_path)
    capture_id = world.analyze(copy=False)
    world.forget_orientation(capture_id)
    with pytest.raises(InsufficientDataError):
        world.prepare(TiltedPhone(mirrored=True)).execute(capture_id)
    assert world.repo.get_playback(capture_id) is None


def test_a_copy_is_prepared_once(tmp_path: Path) -> None:
    world = World(tmp_path)
    capture_id = world.analyze()
    with pytest.raises(ConflictError):
        world.prepare().check(capture_id)


def test_no_copy_without_a_video(tmp_path: Path) -> None:
    world = World(tmp_path)
    capture_id = world.analyze(copy=False, keep_video=False)
    with pytest.raises(NotFoundError):
        world.prepare().check(capture_id)
