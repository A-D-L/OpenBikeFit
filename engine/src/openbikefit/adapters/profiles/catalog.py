"""Load fit profiles: the shipped ones, then the user's own (same id = override)."""

from __future__ import annotations

import json
import logging
from importlib import resources
from pathlib import Path
from typing import Any

from openbikefit.domain.errors import NotFoundError
from openbikefit.domain.fit import (
    DEFAULT_ORDER,
    Approach,
    Area,
    Basis,
    Evidence,
    MetricRange,
    Profile,
    Range,
)

log = logging.getLogger(__name__)

DEFAULT_FILE = "default_profiles.json"


def parse_approach(a: dict[str, Any] | None) -> Approach | None:
    if a is None:
        return None
    order = tuple(Area(x) for x in a.get("order", []))
    return Approach(
        school=str(a["school"]),
        philosophy=str(a.get("philosophy", "")),
        evidence=Evidence(a.get("evidence", Evidence.PRACTICE.value)),
        basis=Basis(a.get("basis", Basis.DYNAMIC.value)),
        static_offset_deg=float(a.get("static_offset_deg", 0.0)),
        order=order or DEFAULT_ORDER,
        needs=tuple(str(n) for n in a.get("needs", [])),
    )


def parse_profiles(data: dict[str, Any]) -> list[Profile]:
    out: list[Profile] = []
    for p in data["profiles"]:
        ranges = {
            metric: MetricRange(
                metric=metric,
                range=Range(float(r["low"]), float(r["high"])),
                unit=str(r.get("unit", "deg")),
                sources=tuple(str(s) for s in r.get("sources", [])),
                note=str(r.get("note", "")),
            )
            for metric, r in p["ranges"].items()
        }
        out.append(
            Profile(
                id=p["id"],
                name=p["name"],
                description=p.get("description", ""),
                ranges=ranges,
                approach=parse_approach(p.get("approach")),
            )
        )
    return out


class ProfileCatalog:
    def __init__(self, user_dir: Path | None = None) -> None:
        text = resources.files(__package__).joinpath(DEFAULT_FILE).read_text(encoding="utf-8")
        self._profiles = {p.id: p for p in parse_profiles(json.loads(text))}
        if user_dir is not None and user_dir.is_dir():
            for f in sorted(user_dir.glob("*.json")):
                for p in parse_profiles(json.loads(f.read_text(encoding="utf-8"))):
                    self._profiles[p.id] = p
                    log.info("loaded user profile %s from %s", p.id, f.name)

    def get(self, profile_id: str) -> Profile:
        try:
            return self._profiles[profile_id]
        except KeyError:
            raise NotFoundError(f"unknown profile {profile_id!r}") from None

    def all(self) -> list[Profile]:
        return list(self._profiles.values())
