"""The WebM copy really holds the frames, warped where the keypoints say (issue #42).

Runs on every OS of the CI: the only proof that each platform's OpenCV wheel ships libvpx.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from openbikefit.adapters.capture.playback import OpenCvPlaybackEncoder
from openbikefit.application.ports import PlaybackFormat
from openbikefit.domain.orientation import (
    apply_affine,
    level_matrix,
    playback_matrix,
    rotate_points,
    upright_size,
)

pytestmark = pytest.mark.integration

RAW = (720, 1280)  # a phone held sideways: frames on their side
TURNS, ROLL = 1, -8.0
FRAMES = 12


def dot_frame(x: int, y: int) -> np.ndarray:
    image = np.zeros((RAW[1], RAW[0], 3), dtype=np.uint8)
    cv2.circle(image, (x, y), 6, (255, 255, 255), -1)
    return image


def test_the_copy_shows_the_dot_where_its_keypoint_lands(tmp_path: Path) -> None:
    up_w, up_h = upright_size(*RAW, TURNS)
    out = (960, 540)
    matrix = playback_matrix(*RAW, TURNS, ROLL, *out)
    encoder = OpenCvPlaybackEncoder(tmp_path, PlaybackFormat(*out, 30.0))
    dots = [(200 + 20 * i, 300 + 30 * i) for i in range(FRAMES)]
    for x, y in dots:
        encoder.write(dot_frame(x, y), matrix)
    path = encoder.finish()

    cap = cv2.VideoCapture(str(path))
    assert int(cap.get(cv2.CAP_PROP_FOURCC)).to_bytes(4, "little") in (b"VP80", b"VP90")
    decoded: list[np.ndarray] = []
    while True:
        ok, image = cap.read()
        if not ok:
            break
        decoded.append(image)
    assert len(decoded) == FRAMES
    for (x, y), image in zip(dots, decoded, strict=True):
        assert image.shape[:2] == (out[1], out[0])
        # The keypoint of the dot, as the pipeline reports it, scaled to the copy.
        keypoint = rotate_points(np.array([[x + 0.5, y + 0.5]]), *RAW, TURNS)
        keypoint = apply_affine(keypoint, level_matrix(up_w, up_h, ROLL))
        expected = keypoint[0] * [out[0] / up_w, out[1] / up_h]
        grey = cv2.GaussianBlur(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (9, 9), 0)
        row, col = np.unravel_index(int(np.argmax(grey)), grey.shape)
        assert np.hypot(col + 0.5 - expected[0], row + 0.5 - expected[1]) < 2.0

    cap.set(cv2.CAP_PROP_POS_FRAMES, 5)  # seeking frame by frame works
    ok, _ = cap.read()
    assert ok
    cap.release()


def test_an_aborted_copy_leaves_no_file(tmp_path: Path) -> None:
    encoder = OpenCvPlaybackEncoder(tmp_path, PlaybackFormat(64, 48, 30.0))
    encoder.write(np.zeros((48, 64, 3), np.uint8), playback_matrix(64, 48, 0, 0.0, 64, 48))
    encoder.abort()
    assert list(tmp_path.iterdir()) == []
