"""Compare measurements: before/after an adjustment (issue #27) and left/right (issue #23).

A change is reported as *notable* only when it exceeds both the measurement floor and twice
the standard error of the difference: the rider must not chase noise.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from openbikefit.domain.analysis import ANKLE_BDC, ANKLE_ROM, HIP_CLOSED, KNEE_BDC, KNEE_TDC

# Residual per-frame angle error of the reference model once its constant offset is removed
# (spike S7, docs/spikes/S7-modeles-de-pose.md). Conservative until session-to-session
# repeatability is measured (issue #35).
MEASUREMENT_FLOOR_DEG = 3.0
# Hip travel: the hip point slides over the skin, in step with the pedalling (issue #74); the
# same 5 mm for a thigh of about 420 mm, without a scale.
MEASUREMENT_FLOOR = {"deg": MEASUREMENT_FLOOR_DEG, "mm": 5.0, "%": 1.2}
SIGNIFICANCE_Z = 2.0

# Metrics that belong to one leg, hence comparable left against right.
BILATERAL_METRICS = (KNEE_BDC, KNEE_TDC, HIP_CLOSED, ANKLE_BDC, ANKLE_ROM)


@dataclass(frozen=True, slots=True)
class MetricStats:
    """What a comparison needs from a metric: its median, spread and number of strokes."""

    median: float
    sd: float
    n: int
    unit: str = "deg"

    @property
    def standard_error(self) -> float:
        if self.n < 2 or not math.isfinite(self.sd):
            return math.nan
        return self.sd / math.sqrt(self.n)


@dataclass(frozen=True, slots=True)
class Difference:
    metric: str
    before: float
    after: float
    change: float  # after - before
    threshold: float  # smallest change considered real
    notable: bool
    unit: str = "deg"


def difference(metric: str, before: MetricStats, after: MetricStats) -> Difference | None:
    """Change of one metric, or None when either side was not measured (or in another unit)."""
    if before.unit != after.unit:
        return None
    if not (math.isfinite(before.median) and math.isfinite(after.median)):
        return None
    change = after.median - before.median
    se = math.hypot(before.standard_error, after.standard_error)
    threshold = MEASUREMENT_FLOOR.get(before.unit, MEASUREMENT_FLOOR_DEG)
    if math.isfinite(se):
        threshold = max(threshold, SIGNIFICANCE_Z * se)
    return Difference(
        metric,
        before.median,
        after.median,
        change,
        threshold,
        abs(change) > threshold,
        before.unit,
    )


def compare(
    before: Mapping[str, MetricStats],
    after: Mapping[str, MetricStats],
    metrics: tuple[str, ...] | None = None,
) -> list[Difference]:
    """Differences for the metrics measured on both sides, in a stable order."""
    names = metrics or tuple(sorted(before.keys() & after.keys()))
    out: list[Difference] = []
    for name in names:
        if name in before and name in after:
            d = difference(name, before[name], after[name])
            if d is not None:
                out.append(d)
    return out


def asymmetry(
    left: Mapping[str, MetricStats], right: Mapping[str, MetricStats]
) -> list[Difference]:
    """Right minus left for the one-leg metrics."""
    return compare(left, right, BILATERAL_METRICS)
