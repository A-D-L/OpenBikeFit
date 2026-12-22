"""Pose processor for the synthetic camera: returns the exact simulated pose.

Lets the whole application (API, live mode, analysis, interface) run without model weights, in
development, in CI and in end-to-end tests.
"""

from __future__ import annotations

from openbikefit import simulation
from openbikefit.application.ports import Frame, ProcessorInfo
from openbikefit.domain.skeleton import ALL_KEYPOINTS, Pose, Side, SkeletonCapabilities


class SimulatedPoseProcessor:
    def __init__(
        self,
        geometry: simulation.RiderGeometry | None = None,
        motion: simulation.Motion | None = None,
        near: Side = "left",
    ) -> None:
        self._g = geometry or simulation.RiderGeometry()
        self._m = motion or simulation.Motion()
        self._near: Side = near

    @property
    def capabilities(self) -> SkeletonCapabilities:
        return ALL_KEYPOINTS

    @property
    def info(self) -> ProcessorInfo:
        return ProcessorInfo("simulated", "0" * 64, "none", "fp64")

    def reset(self) -> None:
        return None

    def process(self, frame: Frame) -> Pose | None:
        return simulation.pose_at(frame.ts_source, self._g, self._m, self._near)
