from __future__ import annotations

from pathlib import Path

import cv2
import pytest
from openbikefit import simulation
from openbikefit.adapters.capture.sources import render_rider

SYNTHETIC_FPS = 30.0
SYNTHETIC_SECONDS = 12.0


def write_synthetic_video(
    path: Path,
    seconds: float = SYNTHETIC_SECONDS,
    fps: float = SYNTHETIC_FPS,
    geometry: simulation.RiderGeometry | None = None,
) -> Path:
    """Write a stick-figure rider video (MJPG/AVI: available in every OpenCV build)."""
    g = geometry or simulation.RiderGeometry()
    m = simulation.Motion()
    width, height = 800, 600
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), fps, (width, height))
    assert writer.isOpened(), "OpenCV cannot write MJPG video"
    half = simulation.scaled(g, 0.5)
    for i in range(int(seconds * fps)):
        writer.write(render_rider(i / fps, width, height, half, m))
    writer.release()
    return path


@pytest.fixture(scope="session")
def synthetic_video(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return write_synthetic_video(tmp_path_factory.mktemp("videos") / "rider.avi")
