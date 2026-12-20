"""Entities of the local data model (ARCHITECTURE.md §9).

The rider is implicit: one local profile in v1. Identifiers are opaque strings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from openbikefit.domain.camera import CameraSetup


class View(StrEnum):
    LEFT = "left"
    RIGHT = "right"
    FRONT = "front"
    REAR = "rear"


class PositionKind(StrEnum):
    HOODS = "hoods"
    DROPS = "drops"
    AERO = "aero"
    TOPS = "tops"


@dataclass(frozen=True, slots=True)
class Bike:
    id: str
    name: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Position:
    id: str
    bike_id: str
    name: str
    kind: PositionKind


@dataclass(frozen=True, slots=True)
class PositionRevision:
    """Snapshot of the bike settings (mm or degrees) at a point in time."""

    id: str
    position_id: str
    created_at: datetime
    settings: dict[str, float] = field(default_factory=lambda: {})
    note: str = ""


def adjustment(before: PositionRevision, after: PositionRevision) -> dict[str, float]:
    """Settings that changed between two revisions, as ``after - before``."""
    keys = before.settings.keys() | after.settings.keys()
    out: dict[str, float] = {}
    for key in sorted(keys):
        a = before.settings.get(key)
        b = after.settings.get(key)
        if a is None or b is None:
            continue
        if b != a:
            out[key] = b - a
    return out


@dataclass(frozen=True, slots=True)
class Video:
    id: str
    sha256: str
    filename: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class Session:
    id: str
    created_at: datetime
    revision_id: str | None = None
    note: str = ""


@dataclass(frozen=True, slots=True)
class Capture:
    id: str
    session_id: str
    view: View
    camera: CameraSetup
    created_at: datetime
    video_id: str | None = None


@dataclass(frozen=True, slots=True)
class TrackKey:
    """What makes a keypoint track unique and immutable."""

    capture_id: str
    model_id: str
    model_sha256: str
    provider: str
    precision: str
    params_hash: str


@dataclass(frozen=True, slots=True)
class KeypointTrackRef:
    id: str
    key: TrackKey
    frames: int
    created_at: datetime


@dataclass(frozen=True, slots=True)
class AnalysisRecord:
    """A stored analysis: the result plus what it was computed from."""

    id: str
    track_id: str
    profile_id: str
    algorithm_version: str
    created_at: datetime
    result_json: str  # serialised AnalysisResult, owned by the storage adapter
