"""SQLite session repository with versioned migrations (ARCHITECTURE.md §9).

Migrations are SQL files numbered ``NNNN_name.sql`` and tracked with ``PRAGMA user_version``.
The database file is copied aside before any migration runs. Each migration runs in its own
transaction with foreign keys off, and the keys are checked before it commits: that is SQLite's
documented way to rebuild a table (https://sqlite.org/lang_altertable.html, "Making Other Kinds
Of Table Schema Changes"). With the keys on, dropping a parent table would cascade.
"""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import struct
import threading
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any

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
from openbikefit.domain.errors import NotFoundError
from openbikefit.domain.symptoms import (
    BodySide,
    RecentChange,
    RedFlag,
    StrokePhase,
    Symptom,
    SymptomKind,
    SymptomReport,
    Trigger,
    Zone,
)

log = logging.getLogger(__name__)

MIGRATIONS_PACKAGE = "openbikefit.adapters.storage.migrations"


def _migrations() -> list[tuple[int, str]]:
    files = resources.files(MIGRATIONS_PACKAGE)
    out: list[tuple[int, str]] = []
    for f in files.iterdir():
        if f.name.endswith(".sql"):
            out.append((int(f.name.split("_", 1)[0]), f.read_text(encoding="utf-8")))
    return sorted(out)


def symptoms_to_json(r: SymptomReport) -> str:
    return json.dumps(
        {
            "symptoms": [
                {
                    "zone": x.zone.value,
                    "side": x.side.value,
                    "kind": x.kind.value,
                    "intensity": x.intensity,
                    "onset_minutes": x.onset_minutes,
                    "triggers": sorted(t.value for t in x.triggers),
                    "phase": x.phase.value,
                    "weeks": x.weeks,
                }
                for x in r.symptoms
            ],
            "red_flags": sorted(f.value for f in r.red_flags),
            "recent_changes": sorted(c.value for c in r.recent_changes),
            "no_improvement_after_changes": r.no_improvement_after_changes,
            "note": r.note,
        }
    )


def symptoms_from_json(text: str) -> SymptomReport:
    d: dict[str, Any] = json.loads(text)
    return SymptomReport(
        symptoms=tuple(
            Symptom(
                zone=Zone(x["zone"]),
                side=BodySide(x["side"]),
                kind=SymptomKind(x["kind"]),
                intensity=int(x["intensity"]),
                onset_minutes=x.get("onset_minutes"),
                triggers=frozenset(Trigger(t) for t in x.get("triggers", [])),
                phase=StrokePhase(x.get("phase", StrokePhase.UNKNOWN.value)),
                weeks=x.get("weeks"),
            )
            for x in d.get("symptoms", [])
        ),
        red_flags=frozenset(RedFlag(f) for f in d.get("red_flags", [])),
        recent_changes=frozenset(RecentChange(c) for c in d.get("recent_changes", [])),
        no_improvement_after_changes=bool(d.get("no_improvement_after_changes", False)),
        note=str(d.get("note", "")),
    )


TS_FORMAT = "<{}d"  # playback timestamps: little-endian float64


def _pack_ts(ts: Sequence[float]) -> bytes:
    return struct.pack(TS_FORMAT.format(len(ts)), *ts)


def _unpack_ts(blob: bytes) -> tuple[float, ...]:
    return struct.unpack(TS_FORMAT.format(len(blob) // struct.calcsize("d")), blob)


def camera_to_json(c: CameraSetup) -> str:
    return json.dumps(asdict(c))


def camera_from_json(text: str) -> CameraSetup:
    d: dict[str, Any] = json.loads(text)
    intr = d.get("intrinsics")
    scale = d.get("scale")
    return CameraSetup(
        device=d["device"],
        width=d["width"],
        height=d["height"],
        fps=d["fps"],
        intrinsics=Intrinsics(
            fx=intr["fx"],
            fy=intr["fy"],
            cx=intr["cx"],
            cy=intr["cy"],
            distortion=Distortion(**intr["distortion"]),
        )
        if intr
        else None,
        scale=Scale(scale["mm_per_px"]) if scale else None,
        distance_mm=d.get("distance_mm"),
        height_mm=d.get("height_mm"),
        turns=d.get("turns"),
        roll_deg=d.get("roll_deg"),
    )


class SqliteRepository:
    """Implements :class:`~openbikefit.application.ports.SessionRepository`."""

    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self.migrate()

    @property
    def schema_version(self) -> int:
        return int(self._db.execute("PRAGMA user_version").fetchone()[0])

    def migrate(self) -> None:
        current = self.schema_version
        pending = [(v, sql) for v, sql in _migrations() if v > current]
        if not pending:
            return
        backup: Path | None = None
        if current > 0:
            backup = self._path.with_suffix(f".v{current}.bak")
            self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            shutil.copy2(self._path, backup)
            log.info("database backed up to %s before migration", backup.name)
        with self._tx() as db:
            db.execute("PRAGMA foreign_keys = OFF")  # a no-op inside a transaction
            try:
                for version, sql in pending:
                    try:
                        self._apply(db, version, sql)
                    except sqlite3.Error:
                        kept = f"; backup kept in {backup.name}" if backup else ""
                        log.exception("database migration to version %d failed%s", version, kept)
                        raise
                    log.info("database migrated to version %d", version)
            finally:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                db.execute("PRAGMA foreign_keys = ON")
            if db.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
                raise sqlite3.OperationalError("foreign keys could not be turned back on")

    @staticmethod
    def _apply(db: sqlite3.Connection, version: int, sql: str) -> None:
        """One migration, committed only if every foreign key still holds."""
        try:
            db.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {version};")
            broken = db.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                tables = sorted({str(r[0]) for r in broken})
                raise sqlite3.IntegrityError(
                    f"migration {version} breaks {len(broken)} foreign key(s) in {tables}"
                )
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise

    def close(self) -> None:
        self._db.close()

    @contextmanager
    def _tx(self) -> Generator[sqlite3.Connection]:
        with self._lock:
            yield self._db

    def _one(self, sql: str, *args: object) -> sqlite3.Row:
        with self._tx() as db:
            row = db.execute(sql, args).fetchone()
        if row is None:
            raise NotFoundError(f"not found: {args[0] if args else sql}")
        return row

    def _all(self, sql: str, *args: object) -> list[sqlite3.Row]:
        with self._tx() as db:
            return db.execute(sql, args).fetchall()

    def _exec(self, sql: str, *args: object) -> int:
        with self._tx() as db:
            return db.execute(sql, args).rowcount

    # sessions --------------------------------------------------------------------------------

    def add_session(self, session: Session) -> None:
        self._exec(
            "INSERT INTO sessions (id, created_at, bike_id, title, settings, note)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            session.id,
            session.created_at.isoformat(),
            session.bike_id,
            session.title,
            json.dumps(session.settings, sort_keys=True),
            session.note,
        )

    def update_session(self, session: Session) -> None:
        updated = self._exec(
            "UPDATE sessions SET bike_id = ?, title = ?, settings = ?, note = ? WHERE id = ?",
            session.bike_id,
            session.title,
            json.dumps(session.settings, sort_keys=True),
            session.note,
            session.id,
        )
        if updated == 0:
            raise NotFoundError(f"session {session.id} not found")

    @staticmethod
    def _session(r: sqlite3.Row) -> Session:
        settings: dict[str, float] = json.loads(r["settings"])
        return Session(
            id=r["id"],
            created_at=datetime.fromisoformat(r["created_at"]),
            bike_id=r["bike_id"],
            title=r["title"],
            settings={k: float(v) for k, v in settings.items()},
            note=r["note"],
        )

    def get_session(self, session_id: str) -> Session:
        return self._session(self._one("SELECT * FROM sessions WHERE id = ?", session_id))

    def list_sessions(self) -> Sequence[Session]:
        return [self._session(r) for r in self._all("SELECT * FROM sessions ORDER BY created_at")]

    def delete_session(self, session_id: str) -> None:
        if self._exec("DELETE FROM sessions WHERE id = ?", session_id) == 0:
            raise NotFoundError(f"session {session_id} not found")

    def list_sessions_for_bike(self, bike_id: str) -> Sequence[Session]:
        rows = self._all("SELECT * FROM sessions WHERE bike_id = ? ORDER BY created_at", bike_id)
        return [self._session(r) for r in rows]

    # symptoms --------------------------------------------------------------------------------

    def set_symptoms(self, session_id: str, report: SymptomReport) -> None:
        self.get_session(session_id)  # NotFoundError for an unknown session
        self._exec(
            "INSERT INTO symptom_reports (session_id, updated_at, report) VALUES (?, ?, ?)"
            " ON CONFLICT(session_id) DO UPDATE SET"
            " updated_at = excluded.updated_at, report = excluded.report",
            session_id,
            datetime.now(UTC).isoformat(),
            symptoms_to_json(report),
        )

    def get_symptoms(self, session_id: str) -> SymptomReport | None:
        rows = self._all("SELECT report FROM symptom_reports WHERE session_id = ?", session_id)
        return symptoms_from_json(rows[0]["report"]) if rows else None

    # bikes -------------------------------------------------------------------------------------

    def add_bike(self, bike: Bike) -> None:
        self._exec(
            "INSERT INTO bikes (id, name, created_at) VALUES (?, ?, ?)",
            bike.id,
            bike.name,
            bike.created_at.isoformat(),
        )

    @staticmethod
    def _bike(r: sqlite3.Row) -> Bike:
        return Bike(r["id"], r["name"], datetime.fromisoformat(r["created_at"]))

    def get_bike(self, bike_id: str) -> Bike:
        return self._bike(self._one("SELECT * FROM bikes WHERE id = ?", bike_id))

    def list_bikes(self) -> Sequence[Bike]:
        return [self._bike(r) for r in self._all("SELECT * FROM bikes ORDER BY created_at")]

    def rename_bike(self, bike_id: str, name: str) -> None:
        if self._exec("UPDATE bikes SET name = ? WHERE id = ?", name, bike_id) == 0:
            raise NotFoundError(f"bike {bike_id} not found")

    def delete_bike(self, bike_id: str) -> None:
        if self._exec("DELETE FROM bikes WHERE id = ?", bike_id) == 0:
            raise NotFoundError(f"bike {bike_id} not found")

    # captures --------------------------------------------------------------------------------

    def add_capture(self, capture: Capture) -> None:
        self._exec(
            "INSERT INTO captures (id, session_id, view, camera, created_at, video_id)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            capture.id,
            capture.session_id,
            capture.view.value,
            camera_to_json(capture.camera),
            capture.created_at.isoformat(),
            capture.video_id,
        )

    @staticmethod
    def _capture(r: sqlite3.Row) -> Capture:
        return Capture(
            id=r["id"],
            session_id=r["session_id"],
            view=View(r["view"]),
            camera=camera_from_json(r["camera"]),
            created_at=datetime.fromisoformat(r["created_at"]),
            video_id=r["video_id"],
        )

    def get_capture(self, capture_id: str) -> Capture:
        return self._capture(self._one("SELECT * FROM captures WHERE id = ?", capture_id))

    def list_captures(self, session_id: str) -> Sequence[Capture]:
        rows = self._all(
            "SELECT * FROM captures WHERE session_id = ? ORDER BY created_at", session_id
        )
        return [self._capture(r) for r in rows]

    def set_capture_camera(self, capture_id: str, camera: CameraSetup) -> None:
        updated = self._exec(
            "UPDATE captures SET camera = ? WHERE id = ?", camera_to_json(camera), capture_id
        )
        if updated == 0:
            raise NotFoundError(f"capture {capture_id} not found")

    def set_capture_view(self, capture_id: str, view: View) -> None:
        if self._exec("UPDATE captures SET view = ? WHERE id = ?", view.value, capture_id) == 0:
            raise NotFoundError(f"capture {capture_id} not found")

    def set_capture_video(self, capture_id: str, video_id: str | None) -> None:
        if self._exec("UPDATE captures SET video_id = ? WHERE id = ?", video_id, capture_id) == 0:
            raise NotFoundError(f"capture {capture_id} not found")

    # videos ----------------------------------------------------------------------------------

    def add_video(self, video: Video) -> None:
        self._exec(
            "INSERT OR IGNORE INTO videos (id, sha256, filename, size_bytes) VALUES (?, ?, ?, ?)",
            video.id,
            video.sha256,
            video.filename,
            video.size_bytes,
        )

    def get_video(self, video_id: str) -> Video:
        r = self._one("SELECT * FROM videos WHERE id = ?", video_id)
        return Video(r["id"], r["sha256"], r["filename"], r["size_bytes"])

    def delete_video(self, video_id: str) -> None:
        self._exec("DELETE FROM videos WHERE id = ?", video_id)

    # playback copies -------------------------------------------------------------------------

    def set_playback(self, capture_id: str, playback: Playback | None) -> None:
        self.get_capture(capture_id)
        with self._tx() as db:
            db.execute("DELETE FROM playbacks WHERE capture_id = ?", (capture_id,))
            if playback is not None:
                db.execute(
                    "INSERT INTO playbacks (capture_id, video_id, fps, ts) VALUES (?, ?, ?, ?)",
                    (capture_id, playback.video_id, playback.fps, _pack_ts(playback.ts)),
                )

    def get_playback(self, capture_id: str) -> Playback | None:
        rows = self._all("SELECT * FROM playbacks WHERE capture_id = ?", capture_id)
        if not rows:
            return None
        r = rows[0]
        return Playback(video_id=r["video_id"], fps=float(r["fps"]), ts=_unpack_ts(r["ts"]))

    # tracks ----------------------------------------------------------------------------------

    def add_track(self, track: KeypointTrackRef) -> None:
        k = track.key
        self._exec(
            "INSERT INTO keypoint_tracks (id, capture_id, model_id, model_sha256, provider,"
            " precision, params_hash, crop, frames, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            track.id,
            k.capture_id,
            k.model_id,
            k.model_sha256,
            k.provider,
            k.precision,
            k.params_hash,
            k.crop,
            track.frames,
            track.created_at.isoformat(),
        )

    @staticmethod
    def _track(r: sqlite3.Row) -> KeypointTrackRef:
        key = TrackKey(
            r["capture_id"],
            r["model_id"],
            r["model_sha256"],
            r["provider"],
            r["precision"],
            r["params_hash"],
            CropMethod(r["crop"]),
        )
        return KeypointTrackRef(r["id"], key, r["frames"], datetime.fromisoformat(r["created_at"]))

    def find_track(self, key: TrackKey) -> KeypointTrackRef | None:
        rows = self._all(
            "SELECT * FROM keypoint_tracks WHERE capture_id = ? AND model_sha256 = ?"
            " AND provider = ? AND precision = ? AND params_hash = ?",
            key.capture_id,
            key.model_sha256,
            key.provider,
            key.precision,
            key.params_hash,
        )
        return self._track(rows[0]) if rows else None

    def list_tracks(self, capture_id: str) -> Sequence[KeypointTrackRef]:
        rows = self._all(
            "SELECT * FROM keypoint_tracks WHERE capture_id = ? ORDER BY created_at", capture_id
        )
        return [self._track(r) for r in rows]

    # analyses --------------------------------------------------------------------------------

    def add_analysis(self, analysis: AnalysisRecord) -> None:
        self._exec(
            "INSERT INTO analyses (id, track_id, profile_id, algorithm_version, created_at, result)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            analysis.id,
            analysis.track_id,
            analysis.profile_id,
            analysis.algorithm_version,
            analysis.created_at.isoformat(),
            analysis.result_json,
        )

    def list_analyses(self, track_id: str) -> Sequence[AnalysisRecord]:
        rows = self._all("SELECT * FROM analyses WHERE track_id = ? ORDER BY created_at", track_id)
        return [
            AnalysisRecord(
                r["id"],
                r["track_id"],
                r["profile_id"],
                r["algorithm_version"],
                datetime.fromisoformat(r["created_at"]),
                r["result"],
            )
            for r in rows
        ]
