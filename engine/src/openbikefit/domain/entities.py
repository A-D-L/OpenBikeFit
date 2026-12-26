"""Entities of the local data model (ARCHITECTURE.md §9).

The rider is implicit: one local profile in v1. Identifiers are opaque strings.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from openbikefit.domain.camera import CameraSetup
from openbikefit.domain.crop import CropMethod
from openbikefit.domain.errors import InvalidSettingsError


class View(StrEnum):
    LEFT = "left"
    RIGHT = "right"
    FRONT = "front"
    REAR = "rear"


SIDE_VIEWS = frozenset({View.LEFT, View.RIGHT})


@dataclass(frozen=True, slots=True)
class Bike:
    id: str
    name: str
    created_at: datetime


MAX_NAME_LENGTH = 80  # bike names and analysis titles


def clean_name(name: str) -> str:
    """A bike name: whitespace collapsed, 1 to ``MAX_NAME_LENGTH`` characters."""
    cleaned = " ".join(name.split())
    if not cleaned or len(cleaned) > MAX_NAME_LENGTH:
        raise InvalidSettingsError(f"a name needs 1 to {MAX_NAME_LENGTH} characters")
    return cleaned


def clean_title(title: str | None) -> str | None:
    """An analysis title: whitespace collapsed; blank means the default title (None)."""
    cleaned = " ".join((title or "").split())
    if not cleaned:
        return None
    if len(cleaned) > MAX_NAME_LENGTH:
        raise InvalidSettingsError(f"a title needs at most {MAX_NAME_LENGTH} characters")
    return cleaned


# Bike settings an analysis may record, with their unit. Lengths in mm, angles in degrees.
SETTING_UNITS: dict[str, str] = {
    "saddle_height": "mm",  # centre of the bottom bracket to the top of the saddle
    "saddle_setback": "mm",  # saddle nose behind the bottom bracket
    "saddle_tilt": "deg",
    "crank_length": "mm",
    "stem_length": "mm",
    "stem_angle": "deg",
    "spacers": "mm",
    "handlebar_reach": "mm",
    "handlebar_drop": "mm",  # saddle top to handlebar top
}
MAX_SETTING_ABS = 2000.0  # nothing on a bike is two metres long: a typo


def validate_settings(settings: dict[str, float]) -> dict[str, float]:
    """Known keys and plausible finite values only."""
    for key, value in settings.items():
        if key not in SETTING_UNITS:
            raise InvalidSettingsError(f"unknown setting {key!r}")
        if not (abs(value) <= MAX_SETTING_ABS):  # also rejects NaN
            raise InvalidSettingsError(f"implausible value for {key}: {value}")
    return dict(settings)


def adjustment(before: Mapping[str, float], after: Mapping[str, float]) -> dict[str, float]:
    """Settings that changed between two analyses, as ``after - before``.

    A setting recorded on one side only is left out: nothing says what it was on the other.
    """
    out: dict[str, float] = {}
    for key in sorted(before.keys() | after.keys()):
        a = before.get(key)
        b = after.get(key)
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
    """One analysis (the interface's word): the views filmed together, on one bike or none.

    ``title`` None means the interface shows its default title (the local date and time).
    ``settings`` are the bike's settings (mm or degrees) during this analysis: copied from the
    bike's previous analysis when it is created, then corrected by the rider.
    """

    id: str
    created_at: datetime
    bike_id: str | None = None
    title: str | None = None
    settings: dict[str, float] = field(default_factory=lambda: {})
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
class Playback:
    """The copy of a capture's video that the interface replays (issue #42).

    Upright and levelled like the keypoints, one frame per source frame at a constant ``fps``:
    frame k of the copy is the source frame taken at ``ts[k]`` (seconds, the track's clock).
    """

    video_id: str
    fps: float
    ts: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class TrackKey:
    """What makes a keypoint track unique and immutable."""

    capture_id: str
    model_id: str
    model_sha256: str
    provider: str
    precision: str
    params_hash: str
    crop: CropMethod = CropMethod.EVERY_FRAME  # where the pose model looked (issue #64)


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
