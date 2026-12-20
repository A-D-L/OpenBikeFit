"""Browse and clean up stored sessions (issue #10)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from openbikefit.application.ports import SessionRepository, TrackStore, VideoStore
from openbikefit.application.serialization import metric_stats
from openbikefit.domain.comparison import Difference, asymmetry
from openbikefit.domain.entities import (
    AnalysisRecord,
    Capture,
    KeypointTrackRef,
    PositionRevision,
    Session,
)
from openbikefit.domain.kinematics import Track


@dataclass(frozen=True, slots=True)
class CaptureDetail:
    capture: Capture
    has_video: bool
    tracks: tuple[KeypointTrackRef, ...]
    analyses: tuple[AnalysisRecord, ...]

    @property
    def latest_result(self) -> dict[str, Any] | None:
        if not self.analyses:
            return None
        latest = max(self.analyses, key=lambda a: a.created_at)
        result: dict[str, Any] = json.loads(latest.result_json)
        return result


@dataclass(frozen=True, slots=True)
class SessionDetail:
    session: Session
    captures: tuple[CaptureDetail, ...]
    revision: PositionRevision | None = None

    def latest_by_side(self) -> dict[str, dict[str, Any]]:
        """Most recent analysis of each filmed side."""
        out: dict[str, dict[str, Any]] = {}
        for capture in sorted(self.captures, key=lambda c: c.capture.created_at):
            result = capture.latest_result
            if result is not None:
                out[str(result.get("side"))] = result
        return out

    @property
    def asymmetry(self) -> list[Difference]:
        """Right minus left, when both sides were analysed in this session."""
        sides = self.latest_by_side()
        if "left" not in sides or "right" not in sides:
            return []
        return asymmetry(metric_stats(sides["left"]), metric_stats(sides["right"]))


class SessionQueries:
    def __init__(self, repository: SessionRepository, tracks: TrackStore) -> None:
        self._repo = repository
        self._tracks = tracks

    def list(self) -> list[Session]:
        return sorted(self._repo.list_sessions(), key=lambda s: s.created_at, reverse=True)

    def detail(self, session_id: str) -> SessionDetail:
        session = self._repo.get_session(session_id)
        captures: list[CaptureDetail] = []
        for capture in self._repo.list_captures(session_id):
            tracks = tuple(self._repo.list_tracks(capture.id))
            analyses = tuple(a for t in tracks for a in self._repo.list_analyses(t.id))
            captures.append(CaptureDetail(capture, capture.video_id is not None, tracks, analyses))
        revision = self._repo.get_revision(session.revision_id) if session.revision_id else None
        return SessionDetail(session, tuple(captures), revision)

    def track(self, track_id: str) -> Track:
        return self._tracks.read(track_id)


class SessionCleanup:
    """Videos are kept by default and can be deleted (ARCHITECTURE.md D10)."""

    def __init__(self, repository: SessionRepository, videos: VideoStore, tracks: TrackStore):
        self._repo = repository
        self._videos = videos
        self._tracks = tracks

    def delete_video(self, capture_id: str) -> None:
        capture = self._repo.get_capture(capture_id)
        if capture.video_id is None:
            return
        video = self._repo.get_video(capture.video_id)
        self._repo.set_capture_video(capture_id, None)
        if not self._video_still_used(video.id):
            self._videos.delete(video)
            self._repo.delete_video(video.id)

    def delete_session(self, session_id: str) -> None:
        for capture in self._repo.list_captures(session_id):
            self.delete_video(capture.id)
            for track in self._repo.list_tracks(capture.id):
                self._tracks.delete(track.id)
        self._repo.delete_session(session_id)

    def disk_usage_bytes(self) -> int:
        return self._videos.used_bytes()

    def _video_still_used(self, video_id: str) -> bool:
        return any(
            c.video_id == video_id
            for s in self._repo.list_sessions()
            for c in self._repo.list_captures(s.id)
        )
