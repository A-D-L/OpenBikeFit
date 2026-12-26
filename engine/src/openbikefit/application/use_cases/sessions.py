"""Browse, edit and clean up stored sessions (issues #10 and #41).

A session is what the interface calls an analysis: the views filmed together, on one bike or
none, with a title the rider can change and the bike settings of the day.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import Any

from openbikefit.application.ports import SessionRepository, TrackStore, VideoStore
from openbikefit.application.serialization import metric_stats
from openbikefit.domain.comparison import Difference, asymmetry
from openbikefit.domain.entities import (
    SIDE_VIEWS,
    AnalysisRecord,
    Bike,
    Capture,
    KeypointTrackRef,
    Playback,
    Session,
    clean_title,
    validate_settings,
)
from openbikefit.domain.errors import NotFoundError
from openbikefit.domain.kinematics import AngleSeries, Track, angle_series, filmed_side
from openbikefit.domain.skeleton import Side


@dataclass(frozen=True, slots=True)
class CaptureDetail:
    capture: Capture
    has_video: bool
    tracks: tuple[KeypointTrackRef, ...]
    analyses: tuple[AnalysisRecord, ...]
    has_playback: bool = False  # a copy the interface can replay (issue #42)

    @property
    def latest_analysis(self) -> AnalysisRecord | None:
        return max(self.analyses, key=lambda a: a.created_at) if self.analyses else None

    @property
    def latest_result(self) -> dict[str, Any] | None:
        latest = self.latest_analysis
        if latest is None:
            return None
        result: dict[str, Any] = json.loads(latest.result_json)
        return result

    @property
    def latest_track(self) -> KeypointTrackRef | None:
        """The track the latest analysis was computed from (else the newest track)."""
        latest = self.latest_analysis
        if latest is not None:
            for track in self.tracks:
                if track.id == latest.track_id:
                    return track
        return max(self.tracks, key=lambda t: t.created_at) if self.tracks else None


@dataclass(frozen=True, slots=True)
class CaptureAngles:
    """Joint angles over time and the detected bottom dead centres, for the report's chart."""

    series: AngleSeries
    bdc_indices: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class SessionDetail:
    session: Session
    captures: tuple[CaptureDetail, ...]
    bike: Bike | None = None

    def _latest_captures_by_side(self) -> dict[str, CaptureDetail]:
        out: dict[str, CaptureDetail] = {}
        for capture in sorted(self.captures, key=lambda c: c.capture.created_at):
            result = capture.latest_result
            if result is not None:
                out[str(result.get("side"))] = capture
        return out

    def latest_by_side(self) -> dict[str, dict[str, Any]]:
        """Most recent analysis of each filmed side."""
        out: dict[str, dict[str, Any]] = {}
        for side, capture in self._latest_captures_by_side().items():
            result = capture.latest_result
            if result is not None:
                out[side] = result
        return out

    @property
    def headline_side(self) -> str | None:
        """The side that sums the session up: left first, as in the list of sessions."""
        sides = self._latest_captures_by_side()
        return next((side for side in ("left", "right") if side in sides), None)

    def headline(self) -> dict[str, Any] | None:
        side = self.headline_side
        return self.latest_by_side().get(side) if side else None

    def profile_of(self, side: str) -> str | None:
        """The fit profile the side's latest analysis applied."""
        capture = self._latest_captures_by_side().get(side)
        analysis = capture.latest_analysis if capture else None
        return analysis.profile_id if analysis else None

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
            captures.append(
                CaptureDetail(
                    capture,
                    capture.video_id is not None,
                    tracks,
                    analyses,
                    self._repo.get_playback(capture.id) is not None,
                )
            )
        bike = self._bike(session.bike_id)
        return SessionDetail(session, tuple(captures), bike)

    def details(self) -> list[SessionDetail]:
        """Every session with its captures, newest first (the home screen's list)."""
        return [self.detail(s.id) for s in self.list()]

    def track(self, track_id: str) -> Track:
        return self._tracks.read(track_id)

    def filmed_sides(self, detail: SessionDetail) -> dict[str, Side]:
        """The side each side view really shows, by capture: the analysis may say otherwise."""
        return {
            c.capture.id: filmed_side(self._tracks.read(ref.id))
            for c in detail.captures
            if c.capture.view in SIDE_VIEWS and (ref := c.latest_track) is not None
        }

    def playback(self, capture_id: str) -> Playback:
        """The capture's playback copy: its frame rate and the source time of each frame."""
        playback = self._repo.get_playback(capture_id)
        if playback is None:
            raise NotFoundError(f"capture {capture_id} has no playback video")
        return playback

    def capture_angles(self, capture_id: str) -> CaptureAngles:
        capture = self._repo.get_capture(capture_id)
        tracks = tuple(self._repo.list_tracks(capture.id))
        analyses = tuple(a for t in tracks for a in self._repo.list_analyses(t.id))
        detail = CaptureDetail(capture, capture.video_id is not None, tracks, analyses)
        ref, result = detail.latest_track, detail.latest_result
        if ref is None or result is None:
            raise NotFoundError(f"capture {capture_id} has not been analysed")
        series = angle_series(self._tracks.read(ref.id), result["side"])
        return CaptureAngles(series, tuple(int(i) for i in result["bdc_indices"]))

    def _bike(self, bike_id: str | None) -> Bike | None:
        return self._repo.get_bike(bike_id) if bike_id is not None else None


class SessionEditor:
    """What the rider changes on an analysis after the fact: title, bike and settings."""

    def __init__(self, repository: SessionRepository) -> None:
        self._repo = repository

    def rename(self, session_id: str, title: str | None) -> Session:
        """A blank title brings the interface's default title back."""
        return self._update(replace(self._repo.get_session(session_id), title=clean_title(title)))

    def assign_bike(self, session_id: str, bike_id: str | None) -> Session:
        """Attach, move or (None) detach an analysis.

        An analysis without settings takes those of the bike's previous analysis, as a new
        analysis would; recorded settings are kept as they are.
        """
        session = self._repo.get_session(session_id)
        settings = session.settings
        if bike_id is not None:
            self._repo.get_bike(bike_id)
            if not settings:
                settings = previous_settings(self._repo, bike_id, session)
        return self._update(replace(session, bike_id=bike_id, settings=settings))

    def set_settings(self, session_id: str, settings: dict[str, float]) -> Session:
        session = self._repo.get_session(session_id)
        return self._update(replace(session, settings=validate_settings(settings)))

    def _update(self, session: Session) -> Session:
        self._repo.update_session(session)
        return session


def previous_settings(
    repository: SessionRepository, bike_id: str, before: Session | None = None
) -> dict[str, float]:
    """The settings of the bike's latest analysis (made before ``before``, when given)."""
    earlier = [
        s
        for s in repository.list_sessions_for_bike(bike_id)
        if before is None or (s.id != before.id and s.created_at <= before.created_at)
    ]
    return dict(earlier[-1].settings) if earlier else {}


class SessionCleanup:
    """Videos are kept by default and can be deleted (ARCHITECTURE.md D10)."""

    def __init__(self, repository: SessionRepository, videos: VideoStore, tracks: TrackStore):
        self._repo = repository
        self._videos = videos
        self._tracks = tracks

    def delete_video(self, capture_id: str) -> None:
        """The capture's video and its playback copy (issue #42)."""
        capture = self._repo.get_capture(capture_id)
        playback = self._repo.get_playback(capture_id)
        if playback is not None:
            self._repo.set_playback(capture_id, None)
            self._forget(playback.video_id)
        if capture.video_id is not None:
            self._repo.set_capture_video(capture_id, None)
            self._forget(capture.video_id)

    def _forget(self, video_id: str) -> None:
        """Remove a video no capture uses any more."""
        if self._video_still_used(video_id):
            return
        video = self._repo.get_video(video_id)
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
        for session in self._repo.list_sessions():
            for c in self._repo.list_captures(session.id):
                playback = self._repo.get_playback(c.id)
                if c.video_id == video_id or (playback and playback.video_id == video_id):
                    return True
        return False
