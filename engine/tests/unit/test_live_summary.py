from __future__ import annotations

import pytest
from openbikefit import simulation as sim
from openbikefit.application.pipeline import FrameResult
from openbikefit.application.use_cases.live_summary import LiveSummariser
from openbikefit.domain.analysis import BACK, KNEE_BDC, AnalysisResult
from openbikefit.domain.fit import MetricRange, Profile, Range
from openbikefit.domain.kinematics import Track

PROFILE = Profile(
    id="test",
    name="Test",
    description="",
    ranges={KNEE_BDC: MetricRange(KNEE_BDC, Range(30.0, 40.0), "deg", ("test",))},
)


def results(track: Track, offset: float = 0.0) -> list[FrameResult]:
    return [
        FrameResult(
            frame_id=i,
            ts_source=float(track.ts[i]) + offset,
            ts_arrival=0.0,
            width=1920,
            height=1080,
            pose=track.pose(i),
            side="left",
            angles={},
            latency_s=0.0,
        )
        for i in range(len(track))
    ]


def feed(summariser: LiveSummariser, frames: list[FrameResult]) -> list[AnalysisResult]:
    return [s for f in frames if (s := summariser.push(f)) is not None]


def test_rolling_summary_matches_the_rider() -> None:
    g = sim.RiderGeometry()
    summaries = feed(LiveSummariser(PROFILE), results(sim.track(15.0, 30.0, g=g)))
    # About one per second once there are enough frames; none crash on a short window.
    assert 10 <= len(summaries) <= 15
    last = summaries[-1]
    assert last.duration_s == pytest.approx(10.0, abs=0.1)  # rolling window
    assert last.metrics[KNEE_BDC].median == pytest.approx(sim.knee_flexion_at_bdc(g), abs=1.0)
    assert last.metrics[BACK].median == pytest.approx(g.back_angle_deg, abs=1.0)
    assert last.cadence_rpm == pytest.approx(90.0, rel=0.03)
    assert [f.metric for f in last.findings] == [KNEE_BDC]


def test_frames_without_rider_and_clock_restarts() -> None:
    summariser = LiveSummariser(PROFILE)
    frames = results(sim.track(4.0, 30.0))
    empty = [
        FrameResult(i, f.ts_source, 0.0, 1920, 1080, None, None, {}, 0.0)
        for i, f in enumerate(frames)
    ]
    assert feed(summariser, empty) == []
    assert feed(summariser, frames[:5]) == []  # the clock went back: window restarted
    assert feed(summariser, frames[5:])
