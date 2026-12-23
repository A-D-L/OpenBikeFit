"""The live recorder writes what the camera sends, whatever its size (a phone gets turned, and
WebRTC lowers then raises the resolution with the network)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from openbikefit.adapters.capture.recorder import OpenCvRecorder
from openbikefit.adapters.capture.sources import VideoFileSource
from openbikefit.application.ports import Frame, SourceInfo

PORTRAIT = SourceInfo(180, 320, 30.0, None, "phone")  # as announced when live mode started


def frame(width: int, height: int, i: int = 0) -> Frame:
    return Frame(np.full((height, width, 3), 128, np.uint8), i / 30.0, 0.0, "phone", i)


def record(directory: Path, sizes: list[tuple[int, int]]) -> tuple[OpenCvRecorder, list[bool]]:
    recorder = OpenCvRecorder(directory, PORTRAIT)
    written = [recorder.write(frame(w, h, i)) for i, (w, h) in enumerate(sizes)]
    recorder.close()
    return recorder, written


def shape_and_count(path: Path) -> tuple[int, int, int]:
    source = VideoFileSource(path)
    try:
        frames = [f.image.shape for f in source.frames()]
    finally:
        source.close()
    assert len(set(frames)) == 1
    return frames[0][1], frames[0][0], len(frames)


@pytest.mark.parametrize(
    ("sizes", "expected"),
    [
        ([(180, 320)] * 10, (180, 320)),
        ([(320, 180)] * 10, (320, 180)),  # turned after live mode started
        ([(160, 90)] * 5 + [(320, 180)] * 5, (320, 180)),  # the network recovers
        ([(320, 180)] * 5 + [(160, 90)] * 5, (320, 180)),  # the network degrades
        ([(640, 360)] * 10, (640, 360)),  # better than announced
    ],
)
def test_every_frame_of_the_same_shape_is_recorded(
    tmp_path: Path, sizes: list[tuple[int, int]], expected: tuple[int, int]
) -> None:
    recorder, written = record(tmp_path, sizes)
    assert all(written)
    assert shape_and_count(recorder.path) == (*expected, len(sizes))


def test_frames_turned_mid_recording_are_left_out(tmp_path: Path) -> None:
    recorder, written = record(tmp_path, [(320, 180)] * 6 + [(180, 320)] * 4)
    assert written == [True] * 6 + [False] * 4
    assert shape_and_count(recorder.path) == (320, 180, 6)


def test_nothing_recorded_closes_cleanly(tmp_path: Path) -> None:
    recorder, _ = record(tmp_path, [])
    assert not recorder.path.exists()
