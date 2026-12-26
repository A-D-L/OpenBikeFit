"""The analysis finds the rider on a few frames only (issue #64), wherever the phone was."""

from __future__ import annotations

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
from openbikefit.application import pipeline
from openbikefit.application.ports import Frame, FrameSource, ProcessorInfo, SourceInfo
from openbikefit.application.use_cases.analyze_video import AnalyzeVideo, AnalyzeVideoRequest
from openbikefit.domain.crop import Box, CropMethod
from openbikefit.domain.errors import CancelledByRiderError, InsufficientDataError
from openbikefit.domain.orientation import rotate_image, rotate_points
from openbikefit.domain.skeleton import ALL_KEYPOINTS, Pose, SkeletonCapabilities

W, H, FPS = 1600, 1200, 30.0
FRAMES = 240
GEOMETRY = simulation.RiderGeometry()


def picture(i: int) -> NDArray[np.uint8]:
    """An upright picture that says its number and which way is up."""
    image = np.zeros((H, W, 3), np.uint8)
    image[0, 0] = 255
    image[1, 1] = (i % 256, i // 256, 1)
    return image


def read(image: NDArray[np.uint8]) -> tuple[int, int]:
    """(frame number, quarter turns from upright)."""
    for turns in range(4):
        back = rotate_image(image, (-turns) % 4)
        if back.shape[:2] == (H, W) and back[0, 0, 0] == 255 and back[1, 1, 2] == 1:
            return int(back[1, 1, 0]) + 256 * int(back[1, 1, 1]), turns
    raise AssertionError("marker not found")


class Video:
    def __init__(self, turns: int = 0) -> None:
        self.turns = turns

    @property
    def info(self) -> SourceInfo:
        w, h = (W, H) if self.turns % 2 == 0 else (H, W)
        return SourceInfo(w, h, FPS, FRAMES, "file:mp4")

    def frames(self) -> Iterator[Frame]:
        for i in range(FRAMES):
            yield Frame(rotate_image(picture(i), self.turns), i / FPS, 0.0, "stored", i)

    def close(self) -> None:
        return None


class TopDown:
    """A detector and a pose model that count their work; the pose needs its rider in the box."""

    def __init__(self, shift: float = 0.0, gone_after: int = FRAMES) -> None:
        self.shift, self.gone_after = shift, gone_after
        self.located = self.posed = 0

    capabilities: SkeletonCapabilities = ALL_KEYPOINTS
    info = ProcessorInfo("top-down", "0" * 64, "none", "fp32")

    def reset(self) -> None:
        return None

    def _pose(self, image: NDArray[np.uint8]) -> Pose | None:
        i, turns = read(image)
        if i >= self.gone_after:
            return None
        pose = simulation.pose_at(i / FPS, GEOMETRY, simulation.Motion())
        xy = pose.xy + np.array([self.shift * i, 0.0])
        return Pose(rotate_points(xy, W, H, turns), pose.conf)

    def locate(self, image: NDArray[np.uint8]) -> Box | None:
        self.located += 1
        pose = self._pose(image)
        return None if pose is None else np.concatenate([pose.xy.min(0), pose.xy.max(0)])

    def pose_in(self, frame: Frame, box: Box) -> Pose | None:
        self.posed += 1
        pose = self._pose(frame.image)
        if pose is None:
            return None
        margin = 0.125 * np.array([box[2] - box[0], box[3] - box[1]])
        inside = ((pose.xy >= box[:2] - margin) & (pose.xy <= box[2:] + margin)).all(1)
        return replace(pose, conf=np.where(inside, pose.conf, 0.0))

    def process(self, frame: Frame) -> Pose | None:
        box = self.locate(frame.image)
        return None if box is None else self.pose_in(frame, box)


class World:
    def __init__(self, tmp_path: Path, video: Video, processor: TopDown) -> None:
        self.repo = SqliteRepository(tmp_path / "db.sqlite3")
        self.tracks = ParquetTrackStore(tmp_path / "tracks")
        self.progress: list[float] = []
        self.file = tmp_path / "ride.mp4"
        self.file.write_bytes(b"video")
        ids = count()

        def open_source(_: Path) -> FrameSource:
            return video

        self.use_case = AnalyzeVideo(
            repository=self.repo,
            videos=FileVideoStore(tmp_path / "videos"),
            tracks=self.tracks,
            open_source=open_source,
            processor=processor,
            profiles=ProfileCatalog().get,
            new_id=lambda: f"id{next(ids)}",
            now=lambda: datetime.now(UTC),
        )

    def run(self) -> tuple[CropMethod, NDArray[np.float64], int]:
        done = self.use_case.execute(AnalyzeVideoRequest(self.file), self.progress.append)
        (ref,) = self.repo.list_tracks(done.capture_id)
        track = self.tracks.read(ref.id)
        turns = self.repo.get_capture(done.capture_id).camera.turns
        assert turns is not None
        return ref.key.crop, track.xy, turns


@pytest.mark.parametrize("camera_turns", [0, 1, 3])
def test_a_steady_rider_is_located_a_few_times_and_read_on_every_frame(
    tmp_path: Path, camera_turns: int
) -> None:
    processor = TopDown()
    world = World(tmp_path, Video(camera_turns), processor)
    crop, xy, turns = world.run()
    assert crop is CropMethod.STEADY
    assert turns == (4 - camera_turns) % 4
    assert len(xy) == FRAMES
    expected = [
        simulation.pose_at(i / FPS, GEOMETRY, simulation.Motion()).xy for i in range(FRAMES)
    ]
    np.testing.assert_allclose(xy, expected, atol=1e-3)
    assert processor.located <= 20  # of 240 frames
    assert world.progress == sorted(world.progress)
    assert world.progress[-1] == 1.0


def test_a_posture_that_does_not_tell_which_way_is_up_stays_fast(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unsure(pose: Pose) -> int | None:
        return None

    monkeypatch.setattr(pipeline, "quarter_turns", unsure)
    processor = TopDown()
    crop, xy, turns = World(tmp_path, Video(), processor).run()
    assert (crop, turns, len(xy)) == (CropMethod.STEADY, 0, FRAMES)
    assert processor.located <= 25


def test_a_turn_understood_late_restarts_on_every_frame(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The boxes found so far were in pictures lying on their side."""
    known = pipeline.quarter_turns
    calls = count()

    def late(pose: Pose) -> int | None:
        return known(pose) if next(calls) > 62 else None

    monkeypatch.setattr(pipeline, "quarter_turns", late)
    crop, _, turns = World(tmp_path, Video(1), TopDown()).run()
    assert crop is CropMethod.EVERY_FRAME
    assert turns == 3


def test_a_moving_rider_is_followed(tmp_path: Path) -> None:
    processor = TopDown(shift=1.5)  # 360 px across the picture
    crop, xy, _ = World(tmp_path, Video(), processor).run()
    assert crop is CropMethod.FOLLOWING
    assert len(xy) == FRAMES
    assert processor.located < FRAMES / 2


def test_frames_after_the_rider_left_have_no_pose(tmp_path: Path) -> None:
    crop, xy, _ = World(tmp_path, Video(), TopDown(gone_after=200)).run()
    assert crop is CropMethod.FOLLOWING
    assert 195 <= len(xy) <= 200


def test_an_empty_video_is_said_so(tmp_path: Path) -> None:
    with pytest.raises(InsufficientDataError):
        World(tmp_path, Video(), TopDown(gone_after=0)).run()


@pytest.mark.parametrize("at", [0.05, 0.6])
def test_a_stop_is_obeyed_while_looking_and_while_reading(tmp_path: Path, at: float) -> None:
    world = World(tmp_path, Video(), TopDown())

    def stop(p: float) -> None:
        if p >= at:
            raise CancelledByRiderError("stopped by the rider")

    with pytest.raises(CancelledByRiderError):
        world.use_case.execute(AnalyzeVideoRequest(world.file), stop)
    assert world.repo.list_sessions() == []
    assert list((tmp_path / "videos").iterdir()) == []
