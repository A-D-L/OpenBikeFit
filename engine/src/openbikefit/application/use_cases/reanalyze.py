"""Analyse a stored keypoint track again: new scale (calibration), profile or side.

Pose inference is the expensive part and its track is immutable: changing the calibration or
the target ranges never needs the video, nor the model (ARCHITECTURE.md §9).
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from openbikefit.application.ports import SessionRepository, TrackStore
from openbikefit.application.serialization import analysis_to_dict
from openbikefit.domain.analysis import AnalysisResult, analyze
from openbikefit.domain.camera import Scale
from openbikefit.domain.entities import SIDE_VIEWS, AnalysisRecord, View
from openbikefit.domain.errors import NotFoundError
from openbikefit.domain.fit import Profile
from openbikefit.domain.skeleton import Side


@dataclass(frozen=True, slots=True)
class ReanalyzeRequest:
    capture_id: str
    profile_id: str | None = None  # None: keep the last one used
    change_scale: bool = False  # True: replace the scale with mm_per_px (None removes it)
    mm_per_px: float | None = None
    side: Side | None = None  # None: keep the last one; else the side the video really shows


class Reanalyze:
    def __init__(
        self,
        repository: SessionRepository,
        tracks: TrackStore,
        profiles: Callable[[str], Profile],
        new_id: Callable[[], str],
        now: Callable[[], datetime],
    ) -> None:
        self._repo = repository
        self._tracks = tracks
        self._profiles = profiles
        self._new_id = new_id
        self._now = now

    def execute(self, request: ReanalyzeRequest) -> AnalysisResult:
        capture = self._repo.get_capture(request.capture_id)
        refs = self._repo.list_tracks(capture.id)
        if not refs:
            raise NotFoundError(f"capture {capture.id} has no keypoint track")
        ref = refs[-1]
        previous = self._repo.list_analyses(ref.id)
        last = max(previous, key=lambda a: a.created_at) if previous else None
        profile_id = request.profile_id or (last.profile_id if last else "road-endurance")
        profile = self._profiles(profile_id)
        side = request.side
        if side is None and last is not None:
            stored_side = json.loads(last.result_json).get("side")
            side = stored_side if stored_side in ("left", "right") else None

        camera = capture.camera
        if request.change_scale:
            scale = Scale(request.mm_per_px) if request.mm_per_px is not None else None
            camera = dataclasses.replace(camera, scale=scale)
            self._repo.set_capture_camera(capture.id, camera)

        if request.side is not None and capture.view in SIDE_VIEWS:
            self._repo.set_capture_view(capture.id, View(request.side))

        track = self._tracks.read(ref.id)
        result = analyze(track, profile, camera.height, camera.scale, side)
        self._repo.add_analysis(
            AnalysisRecord(
                id=self._new_id(),
                track_id=ref.id,
                profile_id=profile.id,
                algorithm_version=result.algorithm_version,
                created_at=self._now(),
                result_json=json.dumps(analysis_to_dict(result)),
            )
        )
        return result
