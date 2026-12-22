"""Analysis of a recorded keypoint track: per-stroke metrics, quality, findings, advice.

This is the single place where a track becomes numbers for the user. Its version is stored with
every analysis so that a result can always be traced back to the algorithm that produced it.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from openbikefit.domain.camera import Scale
from openbikefit.domain.errors import InsufficientDataError
from openbikefit.domain.fit import (
    Finding,
    Profile,
    Recommendation,
    evaluate,
    recommend_saddle_height,
)
from openbikefit.domain.kinematics import (
    CONF_THRESHOLD,
    AngleSeries,
    Track,
    angle_series,
    cadence_rpm,
    filmed_side,
    jitter,
    jump_rate,
    masked,
    median_fps,
    refine_peak,
    smoothing_window,
    stroke_peaks,
    stroke_troughs,
)
from openbikefit.domain.quality import QualityInputs, QualityReport, assess
from openbikefit.domain.skeleton import LEGS, Side

ALGORITHM_VERSION = "1.0.0"
MIN_FRAMES = 10

FloatArray = NDArray[np.float64]

KNEE_BDC = "knee_bdc_flexion"
KNEE_TDC = "knee_tdc_flexion"
HIP_CLOSED = "hip_closed_angle"
BACK = "back_angle"
ELBOW = "elbow_flexion"
ANKLE_BDC = "ankle_bdc_angle"
ANKLE_ROM = "ankle_range_of_motion"


@dataclass(frozen=True, slots=True)
class MetricSummary:
    name: str
    unit: str
    median: float
    sd: float  # stroke-to-stroke (or frame-to-frame for postural metrics)
    n: int
    values: tuple[float, ...]  # one per stroke, for the charts


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    algorithm_version: str
    side: Side
    frames: int
    duration_s: float
    fps: float
    strokes: int
    cadence_rpm: float
    bdc_indices: tuple[int, ...]
    metrics: dict[str, MetricSummary]
    quality: QualityReport
    findings: tuple[Finding, ...]
    recommendations: tuple[Recommendation, ...]
    thigh_px: float
    shin_px: float
    knee_jitter_deg: float


def _summary(name: str, unit: str, values: FloatArray) -> MetricSummary:
    clean = values[~np.isnan(values)]
    if clean.size == 0:
        return MetricSummary(name, unit, float("nan"), float("nan"), 0, ())
    sd = float(np.std(clean, ddof=1)) if clean.size > 1 else float("nan")
    return MetricSummary(
        name,
        unit,
        float(np.median(clean)),
        sd,
        int(clean.size),
        tuple(float(v) for v in values),
    )


def _per_stroke(values: FloatArray, peaks: NDArray[np.intp], reducer: str) -> FloatArray:
    out: list[float] = []
    for a, b in itertools.pairwise(peaks):
        chunk = values[a:b]
        if np.isnan(chunk).all():
            out.append(float("nan"))
        elif reducer == "min":
            out.append(float(np.nanmin(chunk)))
        else:
            out.append(float(np.nanmax(chunk) - np.nanmin(chunk)))
    return np.asarray(out, dtype=np.float64)


def _segment_lengths(track: Track, side: Side) -> tuple[float, float, float]:
    ids = LEGS[side]
    hip, knee, ankle = (masked(track, k) for k in (ids.hip, ids.knee, ids.ankle))
    thigh = np.linalg.norm(hip - knee, axis=1)
    shin = np.linalg.norm(knee - ankle, axis=1)
    leg = np.linalg.norm(hip - ankle, axis=1)

    def med(x: FloatArray) -> float:
        return float(np.nanmedian(x)) if np.any(~np.isnan(x)) else float("nan")

    return med(thigh), med(shin), float(np.nanmax(leg)) if np.any(~np.isnan(leg)) else float("nan")


def compute_metrics(angles: AngleSeries, peaks: NDArray[np.intp]) -> dict[str, MetricSummary]:
    bdc_knee = 180.0 - np.array([refine_peak(angles.knee, int(i)) for i in peaks])
    tdc = stroke_troughs(angles.knee, peaks)
    tdc_knee = 180.0 - angles.knee[tdc] if tdc.size else np.array([np.nan])
    ankle_at_bdc = angles.ankle[peaks] if peaks.size else np.array([np.nan])
    return {
        KNEE_BDC: _summary(KNEE_BDC, "deg", bdc_knee),
        KNEE_TDC: _summary(KNEE_TDC, "deg", tdc_knee),
        HIP_CLOSED: _summary(HIP_CLOSED, "deg", _per_stroke(angles.hip, peaks, "min")),
        BACK: _summary(BACK, "deg", angles.back),
        ELBOW: _summary(ELBOW, "deg", 180.0 - angles.elbow),
        ANKLE_BDC: _summary(ANKLE_BDC, "deg", ankle_at_bdc),
        ANKLE_ROM: _summary(ANKLE_ROM, "deg", _per_stroke(angles.ankle, peaks, "range")),
    }


def analyze(
    track: Track,
    profile: Profile,
    image_height: int,
    scale: Scale | None = None,
    side: Side | None = None,
) -> AnalysisResult:
    if len(track) < MIN_FRAMES:
        raise InsufficientDataError(f"at least {MIN_FRAMES} frames are needed, got {len(track)}")
    side = side or filmed_side(track)
    ids = LEGS[side]
    angles = angle_series(track, side)
    peaks = stroke_peaks(track.ts, angles.knee)
    metrics = compute_metrics(angles, peaks)
    thigh, shin, leg = _segment_lengths(track, side)

    leg_conf = track.conf[:, [ids.hip, ids.knee, ids.ankle]]
    quality = assess(
        QualityInputs(
            mean_keypoint_conf=float(leg_conf.mean()),
            bdc_sd_deg=metrics[KNEE_BDC].sd,
            strokes=int(peaks.size),
            detection_rate=float(np.mean(np.all(leg_conf >= CONF_THRESHOLD, axis=1))),
            jump_rate=jump_rate(track, side),
            leg_height_ratio=leg / image_height if image_height > 0 else float("nan"),
            fps=median_fps(track.ts),
        )
    )

    findings = tuple(
        evaluate(name, metrics[name].median, target)
        for name, target in profile.ranges.items()
        if name in metrics
    )
    recommendations: list[Recommendation] = []
    knee_target = profile.ranges.get(KNEE_BDC)
    knee = metrics[KNEE_BDC].median
    if quality.can_recommend and knee_target is not None and np.isfinite(knee):
        recommendations.append(recommend_saddle_height(knee, thigh, shin, knee_target.range, scale))

    window = smoothing_window(track.ts, peaks)
    return AnalysisResult(
        algorithm_version=ALGORITHM_VERSION,
        side=side,
        frames=len(track),
        duration_s=track.duration_s,
        fps=median_fps(track.ts),
        strokes=int(peaks.size),
        cadence_rpm=cadence_rpm(track.ts, peaks),
        bdc_indices=tuple(int(i) for i in peaks),
        metrics=metrics,
        quality=quality,
        findings=findings,
        recommendations=tuple(recommendations),
        thigh_px=thigh,
        shin_px=shin,
        knee_jitter_deg=jitter(angles.knee, window),
    )
