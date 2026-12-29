"""Plain, JSON-compatible views of domain results (used for storage and by the API).

NaN becomes ``None`` so that every output is valid JSON.
"""

from __future__ import annotations

import math
from typing import Any

from openbikefit.domain.analysis import AnalysisResult, MetricSummary
from openbikefit.domain.comparison import Difference, MetricStats
from openbikefit.domain.fit import Finding, Recommendation
from openbikefit.domain.skeleton import Pose

JsonDict = dict[str, Any]


def num(x: float | None) -> float | None:
    if x is None or not math.isfinite(x):
        return None
    return float(x)


def metric_to_dict(m: MetricSummary) -> JsonDict:
    return {
        "name": m.name,
        "unit": m.unit,
        "median": num(m.median),
        "sd": num(m.sd),
        "n": m.n,
        "values": [num(v) for v in m.values],
    }


def finding_to_dict(f: Finding) -> JsonDict:
    return {
        "metric": f.metric,
        "value": num(f.value),
        "low": f.range.low,
        "high": f.range.high,
        "verdict": f.verdict.value,
        "distance_to_edge": num(f.distance_to_edge),
    }


def recommendation_to_dict(r: Recommendation) -> JsonDict:
    return {
        "kind": r.kind.value,
        "change_mm": num(r.change_mm),
        "direction": r.direction,
        "current_value": num(r.current_value),
        "target_value": num(r.target_value),
        "rationale": r.rationale,
    }


def analysis_to_dict(a: AnalysisResult) -> JsonDict:
    return {
        "algorithm_version": a.algorithm_version,
        "side": a.side,
        "frames": a.frames,
        "duration_s": num(a.duration_s),
        "fps": num(a.fps),
        "strokes": a.strokes,
        "cadence_rpm": num(a.cadence_rpm),
        "bdc_indices": list(a.bdc_indices),
        "metrics": {k: metric_to_dict(v) for k, v in a.metrics.items()},
        "quality": {
            "score": num(a.quality.score),
            "level": a.quality.level.value,
            "components": {k: num(v) for k, v in a.quality.components.items()},
            "issues": [i.value for i in a.quality.issues],
            "can_recommend": a.quality.can_recommend,
        },
        "findings": [finding_to_dict(f) for f in a.findings],
        "recommendations": [recommendation_to_dict(r) for r in a.recommendations],
        "thigh_px": num(a.thigh_px),
        "shin_px": num(a.shin_px),
        "knee_jitter_deg": num(a.knee_jitter_deg),
    }


def pose_to_list(pose: Pose) -> list[list[float | None]]:
    """``[[x, y, conf], …]`` in canonical order; missing coordinates are ``None``."""
    return [
        [num(float(pose.xy[i, 0])), num(float(pose.xy[i, 1])), float(pose.conf[i])]
        for i in range(pose.xy.shape[0])
    ]


def _float(x: object) -> float:
    return float(x) if isinstance(x, int | float) else math.nan


def metric_stats(result: JsonDict) -> dict[str, MetricStats]:
    """The comparable part of a stored analysis: median, spread and count per metric."""
    metrics: dict[str, JsonDict] = result.get("metrics", {})
    return {
        name: MetricStats(
            _float(m.get("median")),
            _float(m.get("sd")),
            int(m.get("n", 0)),
            str(m.get("unit", "deg")),
        )
        for name, m in metrics.items()
    }


def difference_to_dict(d: Difference) -> JsonDict:
    return {
        "metric": d.metric,
        "before": num(d.before),
        "after": num(d.after),
        "change": num(d.change),
        "threshold": num(d.threshold),
        "notable": d.notable,
        "unit": d.unit,
    }
