"""Bikes, positions and the history of their settings (issues #26 and #27).

A revision is a snapshot of the settings; sessions measured on that revision hang from it. The
history of a position lists its revisions in order, what changed between consecutive ones,
and how the measurements moved, so the rider sees whether an adjustment did what it should.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from openbikefit.application.ports import SessionRepository
from openbikefit.application.serialization import metric_stats
from openbikefit.application.use_cases.sessions import SessionQueries
from openbikefit.domain.comparison import Difference, compare
from openbikefit.domain.entities import (
    Bike,
    Position,
    PositionKind,
    PositionRevision,
    Session,
    adjustment,
    validate_settings,
)
from openbikefit.domain.errors import InvalidSettingsError

DEFAULT_POSITION = ("Cocottes", PositionKind.HOODS)
MAX_NAME_LENGTH = 80


def _clean_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not cleaned or len(cleaned) > MAX_NAME_LENGTH:
        raise InvalidSettingsError(f"a name needs 1 to {MAX_NAME_LENGTH} characters")
    return cleaned


@dataclass(frozen=True, slots=True)
class BikeDetail:
    bike: Bike
    positions: tuple[Position, ...]


@dataclass(frozen=True, slots=True)
class MeasuredSession:
    session: Session
    result: dict[str, Any] | None  # latest analysis of the session (any side)


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    revision: PositionRevision
    adjustment: dict[str, float]  # settings changed since the previous revision
    sessions: tuple[MeasuredSession, ...]
    changes: tuple[Difference, ...]  # metrics against the previous measured revision


@dataclass(frozen=True, slots=True)
class PositionHistory:
    bike: Bike
    position: Position
    entries: tuple[HistoryEntry, ...]


class BikeCatalog:
    def __init__(
        self,
        repository: SessionRepository,
        sessions: SessionQueries,
        new_id: Callable[[], str],
        now: Callable[[], datetime],
    ) -> None:
        self._repo = repository
        self._sessions = sessions
        self._new_id = new_id
        self._now = now

    # bikes -----------------------------------------------------------------------------------

    def create_bike(self, name: str) -> BikeDetail:
        bike = Bike(self._new_id(), _clean_name(name), self._now())
        self._repo.add_bike(bike)
        position = Position(self._new_id(), bike.id, *DEFAULT_POSITION)
        self._repo.add_position(position)
        return BikeDetail(bike, (position,))

    def list(self) -> list[BikeDetail]:
        return [
            BikeDetail(b, tuple(self._repo.list_positions(b.id))) for b in self._repo.list_bikes()
        ]

    def rename_bike(self, bike_id: str, name: str) -> None:
        self._repo.rename_bike(bike_id, _clean_name(name))

    def delete_bike(self, bike_id: str) -> None:
        """Positions and revisions go with the bike; sessions stay, unlinked."""
        self._repo.delete_bike(bike_id)

    # positions -------------------------------------------------------------------------------

    def add_position(self, bike_id: str, name: str, kind: PositionKind) -> Position:
        self._repo.get_bike(bike_id)
        position = Position(self._new_id(), bike_id, _clean_name(name), kind)
        self._repo.add_position(position)
        return position

    def delete_position(self, position_id: str) -> None:
        self._repo.delete_position(position_id)

    # revisions -------------------------------------------------------------------------------

    def add_revision(
        self, position_id: str, settings: dict[str, float], note: str = ""
    ) -> PositionRevision:
        self._repo.get_position(position_id)
        revision = PositionRevision(
            self._new_id(), position_id, self._now(), validate_settings(settings), note.strip()
        )
        self._repo.add_revision(revision)
        return revision

    def latest_revision(self, position_id: str) -> PositionRevision | None:
        revisions = self._repo.list_revisions(position_id)
        return revisions[-1] if revisions else None

    def history(self, position_id: str) -> PositionHistory:
        position = self._repo.get_position(position_id)
        bike = self._repo.get_bike(position.bike_id)
        entries: list[HistoryEntry] = []
        previous: PositionRevision | None = None
        previous_result: dict[str, Any] | None = None
        for revision in self._repo.list_revisions(position_id):
            measured = tuple(
                MeasuredSession(s, self._latest_result(s.id))
                for s in self._repo.list_sessions_for_revision(revision.id)
            )
            latest = next((m.result for m in reversed(measured) if m.result), None)
            changes: tuple[Difference, ...] = ()
            if latest and previous_result and latest.get("side") == previous_result.get("side"):
                changes = tuple(compare(metric_stats(previous_result), metric_stats(latest)))
            entries.append(
                HistoryEntry(
                    revision,
                    adjustment(previous, revision) if previous else {},
                    measured,
                    changes,
                )
            )
            previous = revision
            if latest:
                previous_result = latest
        return PositionHistory(bike, position, tuple(entries))

    def _latest_result(self, session_id: str) -> dict[str, Any] | None:
        detail = self._sessions.detail(session_id)
        results = [
            (c.capture.created_at, c.latest_result) for c in detail.captures if c.latest_result
        ]
        return max(results, key=lambda r: r[0])[1] if results else None
