"""Complete advice for a session: its questionnaire combined with its analyses."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from openbikefit.application.ports import SessionRepository
from openbikefit.application.use_cases.sessions import SessionDetail, SessionQueries
from openbikefit.domain.advice import FitAdvice, Measurement, advise
from openbikefit.domain.fit import Profile, RecommendationKind
from openbikefit.domain.symptoms import SymptomReport


@dataclass(frozen=True, slots=True)
class SessionAdvice:
    report: SymptomReport
    profile: Profile
    advice: FitAdvice
    measurements: dict[str, Measurement]


def measurement_from_result(result: dict[str, Any]) -> Measurement:
    """A stored analysis (see application.serialization) as advice input."""
    metrics = {
        name: float(m["median"])
        for name, m in result.get("metrics", {}).items()
        if m.get("median") is not None
    }
    change: float | None = None
    for r in result.get("recommendations", []):
        if r.get("kind") == RecommendationKind.SADDLE_HEIGHT.value and r.get("change_mm"):
            change = float(r["change_mm"])
    reliable = bool(result.get("quality", {}).get("can_recommend", False))
    return Measurement(metrics, reliable, change)


def session_measurements(detail: SessionDetail) -> dict[str, Measurement]:
    return {side: measurement_from_result(r) for side, r in detail.latest_by_side().items()}


class FitAdvisor:
    def __init__(
        self,
        repository: SessionRepository,
        sessions: SessionQueries,
        profiles: Callable[[str], Profile],
    ) -> None:
        self._repo = repository
        self._sessions = sessions
        self._profiles = profiles

    def save(self, session_id: str, report: SymptomReport) -> None:
        self._repo.set_symptoms(session_id, report)

    def report(self, session_id: str) -> SymptomReport:
        self._repo.get_session(session_id)  # NotFoundError for an unknown session
        return self._repo.get_symptoms(session_id) or SymptomReport()

    def advise(self, session_id: str, profile_id: str) -> SessionAdvice:
        detail = self._sessions.detail(session_id)
        report = self._repo.get_symptoms(session_id) or SymptomReport()
        profile = self._profiles(profile_id)
        measurements = session_measurements(detail)
        views = frozenset(c.capture.view.value for c in detail.captures)
        return SessionAdvice(
            report, profile, advise(report, profile, measurements, views), measurements
        )
