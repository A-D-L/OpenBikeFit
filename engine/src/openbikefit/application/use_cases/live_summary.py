"""Per-stroke summary of the last seconds of live mode (issue #19).

The same analysis as a recording, run on a rolling window: knee at the bottom of the stroke,
hip, back, cadence and reliability, refreshed about once a second. Indicative values only:
recommendations stay with the reference recording (ARCHITECTURE.md D11).
"""

from __future__ import annotations

from collections import deque

from openbikefit.application.pipeline import FrameResult
from openbikefit.domain.analysis import MIN_FRAMES, AnalysisResult, analyze
from openbikefit.domain.errors import InsufficientDataError
from openbikefit.domain.fit import Profile
from openbikefit.domain.kinematics import Track
from openbikefit.domain.skeleton import Pose, Side

LIVE_WINDOW_S = 10.0  # enough for a reliable median at 60-100 rpm
SUMMARY_PERIOD_S = 1.0


class LiveSummariser:
    """Keeps the last ``window_s`` seconds of poses; ``push`` returns a summary when one is due."""

    def __init__(
        self,
        profile: Profile,
        side: Side | None = None,
        window_s: float = LIVE_WINDOW_S,
        period_s: float = SUMMARY_PERIOD_S,
    ) -> None:
        self._profile = profile
        self._side: Side | None = side
        self._window_s = window_s
        self._period_s = period_s
        self._ts: deque[float] = deque()
        self._poses: deque[Pose] = deque()
        self._height = 0
        self._last_summary = float("-inf")
        self._last_ts = float("-inf")

    def push(self, result: FrameResult) -> AnalysisResult | None:
        ts = result.ts_source
        if ts <= self._last_ts:
            self.reset()  # the source restarted its clock
        self._last_ts = ts
        if result.pose is not None:
            self._ts.append(ts)
            self._poses.append(result.pose)
            self._height = result.height
        while self._ts and self._ts[0] < ts - self._window_s:
            self._ts.popleft()
            self._poses.popleft()
        if ts - self._last_summary < self._period_s:
            return None
        self._last_summary = ts
        return self.summary()

    def summary(self) -> AnalysisResult | None:
        if len(self._ts) < MIN_FRAMES:
            return None
        track = Track.from_poses(list(self._ts), list(self._poses))
        try:
            return analyze(track, self._profile, self._height, side=self._side)
        except InsufficientDataError:
            return None

    def reset(self) -> None:
        self._ts.clear()
        self._poses.clear()
        self._last_summary = float("-inf")
        self._last_ts = float("-inf")
