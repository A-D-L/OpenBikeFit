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
from openbikefit.domain.crop import CropMethod
from openbikefit.domain.entities import (
    AnalysisRecord,
    Bike,
    Capture,
    KeypointTrackRef,
    Playback,
    Session,
    TrackKey,
    Video,
    View,
)
from openbikefit.domain.errors import ConflictError, NotFoundError
from openbikefit.domain.symptoms import SymptomReport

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
    key = TrackKey(
        "c1", "rtmpose-m", "f" * 64, "CPUExecutionProvider", "fp32", "p", CropMethod.STEADY
    )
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


def test_sessions_hang_from_bikes(tmp_path: Path) -> None:
    repo = SqliteRepository(tmp_path / "db.sqlite3")
    repo.add_bike(Bike("b1", "Route", NOW))
    later = NOW.replace(hour=11)
    repo.add_session(Session("s2", later, bike_id="b1", settings={"saddle_height": 726.0}))
    repo.add_session(Session("s1", NOW, bike_id="b1", title="Cocottes"))
    repo.add_session(Session("s3", NOW))
    assert [s.id for s in repo.list_sessions_for_bike("b1")] == ["s1", "s2"]
    assert repo.get_session("s2").settings == {"saddle_height": 726.0}
    assert repo.get_session("s1").title == "Cocottes"

    renamed = Session("s3", NOW, bike_id="b1", title="Aéro", settings={"spacers": 10}, note="n")
    repo.update_session(renamed)
    assert repo.get_session("s3") == renamed
    with pytest.raises(NotFoundError):
        repo.update_session(Session("nope", NOW))

    repo.delete_bike("b1")  # the analyses stay, without a bike
    assert repo.get_session("s2").bike_id is None
    assert repo.get_session("s2").settings == {"saddle_height": 726.0}
    assert repo.list_sessions_for_bike("b1") == []
    repo.close()


V4_FIXTURE = """
INSERT INTO bikes VALUES ('b1', 'Route', '2026-12-01T10:00:00+00:00');
INSERT INTO positions VALUES ('p1', 'b1', 'Cocottes', 'hoods');
INSERT INTO positions VALUES ('p2', 'b1', 'Bas', 'drops');
INSERT INTO position_revisions VALUES ('r0', 'p1', '2026-12-01T10:00:00+00:00', '{}', '');
INSERT INTO position_revisions
    VALUES ('r1', 'p2', '2026-12-02T10:00:00+00:00', '{"saddle_height": 726}', 'selle +6');
INSERT INTO sessions VALUES ('s0', '2026-12-01T11:00:00+00:00', 'r0', '');
INSERT INTO sessions VALUES ('s1', '2026-12-02T11:00:00+00:00', 'r1', '');
INSERT INTO sessions VALUES ('s2', '2026-12-03T11:00:00+00:00', NULL, 'sans vélo');
INSERT INTO captures VALUES ('c0', 's0', 'left', '$CAM', '2026-12-01T11:00:00+00:00', NULL);
INSERT INTO captures VALUES ('c1', 's1', 'left', '$CAM', '2026-12-02T11:00:00+00:00', NULL);
INSERT INTO captures VALUES ('c2', 's2', 'left', '$CAM', '2026-12-03T11:00:00+00:00', NULL);
INSERT INTO symptom_reports VALUES ('s0', '2026-12-01T12:00:00+00:00', '{}');
""".replace("$CAM", camera_to_json(CameraSetup("file:mp4", 1280, 720, 30.0)))


def _database_at(path: Path, version: int, monkeypatch: pytest.MonkeyPatch, sql: str) -> None:
    """A database migrated up to ``version`` only, then filled with raw SQL."""
    original = sqlite_module._migrations  # pyright: ignore[reportPrivateUsage]
    with monkeypatch.context() as m:
        m.setattr(sqlite_module, "_migrations", lambda: [x for x in original() if x[0] <= version])
        SqliteRepository(path).close()
    db = sqlite3.connect(path)
    db.executescript(sql)
    db.close()


def _tables(path: Path) -> set[str]:
    db = sqlite3.connect(path)
    rows = db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    db.close()
    return {r[0] for r in rows}


def test_migration_5_moves_sessions_to_bikes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "db.sqlite3"
    _database_at(path, 4, monkeypatch, V4_FIXTURE)

    repo = SqliteRepository(path)
    assert repo.schema_version >= 5
    s0 = repo.get_session("s0")  # the rider's real case: an empty revision
    assert (s0.bike_id, s0.settings, s0.title, s0.note) == ("b1", {}, None, "")
    s1 = repo.get_session("s1")
    assert (s1.bike_id, s1.settings, s1.note) == ("b1", {"saddle_height": 726.0}, "selle +6")
    s2 = repo.get_session("s2")
    assert (s2.bike_id, s2.settings, s2.note) == (None, {}, "sans vélo")
    # Rebuilding the sessions table must not cascade into what hangs from it.
    assert [c.id for c in repo.list_captures("s0")] == ["c0"]
    assert [c.id for c in repo.list_captures("s1")] == ["c1"]
    assert repo.get_symptoms("s0") == SymptomReport()
    assert [s.id for s in repo.list_sessions_for_bike("b1")] == ["s0", "s1"]
    db = repo._db  # pyright: ignore[reportPrivateUsage]
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    repo.delete_session("s1")  # the cascade still works after the rebuild
    assert repo.list_captures("s1") == []
    repo.close()
    assert not {"positions", "position_revisions"} & _tables(path)
    assert (tmp_path / "db.v4.bak").exists()


def _with_extra_migration(monkeypatch: pytest.MonkeyPatch, version: int, sql: str) -> None:
    original = sqlite_module._migrations  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(sqlite_module, "_migrations", lambda: [*original(), (version, sql)])


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO captures VALUES ('x', 'missing', 'left', '{}', '2026-12-01', NULL);",
        "CREATE TABLE broken (;",
    ],
    ids=["foreign-key-violation", "syntax-error"],
)
def test_failed_migration_rolls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sql: str
) -> None:
    path = tmp_path / "db.sqlite3"
    repo = SqliteRepository(path)
    version = repo.schema_version
    repo.add_session(Session("s1", NOW))
    repo.close()

    _with_extra_migration(monkeypatch, version + 1, f"CREATE TABLE extra (x INTEGER);\n{sql}")
    with pytest.raises(sqlite3.DatabaseError):
        SqliteRepository(path)
    monkeypatch.undo()

    repo = SqliteRepository(path)  # still usable, at the old version, foreign keys on
    assert repo.schema_version == version
    db = repo._db  # pyright: ignore[reportPrivateUsage]
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert "extra" not in _tables(path)
    assert repo.get_session("s1").id == "s1"
    repo.close()


def test_runner_restores_foreign_keys_after_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "db.sqlite3"
    repo = SqliteRepository(path)
    version = repo.schema_version
    _with_extra_migration(monkeypatch, version + 1, "CREATE TABLE broken (;")
    with pytest.raises(sqlite3.DatabaseError):
        repo.migrate()
    db = repo._db  # pyright: ignore[reportPrivateUsage]
    assert not db.in_transaction
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert repo.schema_version == version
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
