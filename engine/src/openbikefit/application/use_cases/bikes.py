"""Bikes and the before / after of their analyses (issues #27 and #41).

Every analysis made with a bike is added to it, with the bike's settings of the day. Each
analysis is compared with the bike's previous analysis that filmed the same side under the same
fit profile: which settings changed, and how the measurements moved. So the rider sees whether
an adjustment did what it should, without managing positions or revisions.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from openbikefit.application.ports import SessionRepository
from openbikefit.application.serialization import metric_stats
from openbikefit.application.use_cases.sessions import SessionDetail, SessionQueries
from openbikefit.domain.comparison import Difference, compare
from openbikefit.domain.entities import Bike, Session, adjustment, clean_name


@dataclass(frozen=True, slots=True)
class Comparison:
    """An analysis against the previous one of its bike (same side, same fit profile).

    ``adjustment`` lists the settings changed as recorded: settings are carried over from one
    analysis to the next, so an empty adjustment means none was noted, not that none was made.
    """

    previous: Session
    adjustment: dict[str, float]
    changes: tuple[Difference, ...]


@dataclass(frozen=True, slots=True)
class BikeAnalysis:
    detail: SessionDetail
    comparison: Comparison | None


@dataclass(frozen=True, slots=True)
class BikeHistory:
    bike: Bike
    analyses: tuple[BikeAnalysis, ...]  # oldest first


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

    def create_bike(self, name: str) -> Bike:
        bike = Bike(self._new_id(), clean_name(name), self._now())
        self._repo.add_bike(bike)
        return bike

    def get(self, bike_id: str) -> Bike:
        return self._repo.get_bike(bike_id)

    def list(self) -> list[Bike]:
        return list(self._repo.list_bikes())

    def rename_bike(self, bike_id: str, name: str) -> None:
        self._repo.rename_bike(bike_id, clean_name(name))

    def delete_bike(self, bike_id: str) -> None:
        """The bike's analyses stay, without a bike."""
        self._repo.delete_bike(bike_id)

    def session_ids(self, bike_id: str) -> tuple[str, ...]:
        """The bike's analyses, oldest first; NotFoundError for an unknown bike."""
        self._repo.get_bike(bike_id)
        return tuple(s.id for s in self._repo.list_sessions_for_bike(bike_id))

    def history(self, bike_id: str) -> BikeHistory:
        bike = self._repo.get_bike(bike_id)
        details = [self._sessions.detail(s.id) for s in self._repo.list_sessions_for_bike(bike_id)]
        analyses = tuple(BikeAnalysis(d, _compare(details[:i], d)) for i, d in enumerate(details))
        return BikeHistory(bike, analyses)

    def comparison(self, session_id: str) -> Comparison | None:
        """The before / after of one analysis; None without a bike or an earlier match."""
        session = self._repo.get_session(session_id)
        if session.bike_id is None:
            return None
        details: list[SessionDetail] = []
        for s in self._repo.list_sessions_for_bike(session.bike_id):
            if s.id == session_id:
                return _compare(details, self._sessions.detail(s.id))
            details.append(self._sessions.detail(s.id))
        return None


def _compare(earlier: Sequence[SessionDetail], current: SessionDetail) -> Comparison | None:
    """Against the latest earlier analysis of the same side under the same fit profile.

    Another profile means another posture (an aero set-up against the hoods): its angles would
    pass for the effect of a settings change.
    """
    side = current.headline_side
    result = current.headline()
    if side is None or result is None:
        return None
    profile = current.profile_of(side)
    for previous in reversed(earlier):
        before = previous.latest_by_side().get(side)
        if before is None or previous.profile_of(side) != profile:
            continue
        return Comparison(
            previous.session,
            adjustment(previous.session.settings, current.session.settings),
            tuple(compare(metric_stats(before), metric_stats(result))),
        )
    return None
