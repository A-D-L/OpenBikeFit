from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import openbikefit.adapters.storage.sqlite as sqlite_module
import pytest
from openbikefit import simulation as sim
from openbikefit.adapters.storage.files import FileVideoStore, ParquetTrackStore
from openbikefit.adapters.storage.sqlite import SqliteRepository, camera_from_json, camera_to_json
from openbikefit.domain.camera import CameraSetup, Distortion, Intrinsics, Scale
from openbikefit.domain.entities import (
    AnalysisRecord,
    Capture,
    KeypointTrackRef,
    Playback,
    Session,
    TrackKey,
    Video,
    View,
)
from openbikefit.domain.errors import ConflictError, NotFoundError

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
CAMERA = CameraSetup(
    "file:mp4",
    1920,
    1080,
    60.0,
    Intrinsics(1500, 1500, 960, 540, Distortion(k1=-0.1)),
    Scale(0.8),
)


def test_camera_json_roundtrip() -> None:
    assert camera_from_json(camera_to_json(CAMERA)) == CAMERA
    bare = CameraSetup("webcam:0", 1280, 720, 30.0)
    assert camera_from_json(camera_to_json(bare)) == bare


def test_camera_orientation_roundtrip_and_old_json() -> None:
    turned = CameraSetup("file:mp4", 1280, 720, 30.0, turns=3, roll_deg=-8.0)
    assert camera_from_json(camera_to_json(turned)) == turned
    old = '{"device": "file:mp4", "width": 1280, "height": 720, "fps": 30.0}'
    assert camera_from_json(old).turns is None  # analysed before #42: unknown


def test_playback_roundtrip_and_cascade(tmp_path: Path) -> None:
    repo = SqliteRepository(tmp_path / "db.sqlite3")
    repo.add_session(Session("s1", NOW))
    repo.add_video(Video("v1", "a" * 64, "a.mp4", 10))
    repo.add_video(Video("p1", "b" * 64, "b.webm", 5))
    repo.add_capture(Capture("c1", "s1", View.LEFT, CAMERA, NOW, "v1"))
    assert repo.get_playback("c1") is None
    playback = Playback("p1", 30.0, (79.563, 79.596, 79.63))
    repo.set_playback("c1", playback)
    assert repo.get_playback("c1") == playback
    repo.delete_video("p1")  # the copy's file is gone: so is the playback
    assert repo.get_playback("c1") is None
    repo.set_playback("c1", Playback("v1", 25.0, ()))
    repo.set_playback("c1", None)
    assert repo.get_playback("c1") is None
    with pytest.raises(NotFoundError):
        repo.set_playback("nope", playback)
    repo.close()


def test_repository_crud_and_cascade(tmp_path: Path) -> None:
    repo = SqliteRepository(tmp_path / "db.sqlite3")
    assert repo.schema_version >= 1
    repo.add_session(Session("s1", NOW, note="premier essai"))
    repo.add_video(Video("v1", "a" * 64, "a.mp4", 10))
    repo.add_capture(Capture("c1", "s1", View.LEFT, CAMERA, NOW, "v1"))
    key = TrackKey("c1", "rtmpose-m", "f" * 64, "CPUExecutionProvider", "fp32", "p")
    repo.add_track(KeypointTrackRef("t1", key, 100, NOW))
    repo.add_analysis(AnalysisRecord("a1", "t1", "road-endurance", "1.0.0", NOW, "{}"))

    assert repo.get_session("s1").note == "premier essai"
    assert repo.get_capture("c1").camera == CAMERA
    assert repo.find_track(key) is not None
    assert repo.find_track(TrackKey("c1", "x", "0", "cpu", "fp32", "p")) is None
    assert [a.id for a in repo.list_analyses("t1")] == ["a1"]

    repo.set_capture_video("c1", None)
    assert repo.get_capture("c1").video_id is None
    repo.delete_session("s1")
    assert repo.list_sessions() == []
    assert repo.list_tracks("c1") == []
    with pytest.raises(NotFoundError):
        repo.get_session("s1")
    with pytest.raises(NotFoundError):
        repo.delete_session("s1")
    repo.close()


def test_migrations_are_idempotent_and_back_up_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "db.sqlite3"
    repo = SqliteRepository(path)
    version = repo.schema_version
    repo.add_session(Session("s1", NOW))
    repo.close()
    SqliteRepository(path).close()
    assert not list(tmp_path.glob("*.bak"))

    original = sqlite_module._migrations  # pyright: ignore[reportPrivateUsage]
    extra = (version + 1, "CREATE TABLE extra (x INTEGER);")
    monkeypatch.setattr(sqlite_module, "_migrations", lambda: [*original(), extra])
    repo = SqliteRepository(path)
    assert repo.schema_version == version + 1
    assert repo.get_session("s1").id == "s1"
    repo.close()
    (backup,) = tmp_path.glob("*.bak")
    old = sqlite3.connect(backup)
    assert old.execute("PRAGMA user_version").fetchone()[0] == version
    old.close()


def test_track_store_roundtrip_and_immutability(tmp_path: Path) -> None:
    store = ParquetTrackStore(tmp_path)
    track = sim.track(2.0, 30.0, m=sim.Motion(noise_px=0.5))
    store.write("t1", track, {"model_id": "simulated"})
    back = store.read("t1")
    np.testing.assert_allclose(back.ts, track.ts)
    np.testing.assert_allclose(back.xy, track.xy, atol=1e-3)  # stored as float32
    np.testing.assert_allclose(back.conf, track.conf, atol=1e-6)
    assert store.metadata("t1")["model_id"] == "simulated"
    with pytest.raises(ConflictError):
        store.write("t1", track, {})
    with pytest.raises(NotFoundError):
        store.read("../etc")
    store.delete("t1")
    with pytest.raises(NotFoundError):
        store.read("t1")


def test_video_store_deduplicates(tmp_path: Path) -> None:
    src = tmp_path / "in.mp4"
    src.write_bytes(b"fake video bytes")
    store = FileVideoStore(tmp_path / "videos")
    a = store.import_file(src)
    b = store.import_file(src)
    assert a == b
    assert store.path(a).read_bytes() == b"fake video bytes"
    assert store.used_bytes() == len(b"fake video bytes")
    store.delete(a)
    assert store.used_bytes() == 0
    with pytest.raises(NotFoundError):
        store.import_file(tmp_path / "missing.mp4")
