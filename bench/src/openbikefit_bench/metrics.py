"""Angle, pedal-stroke and stability metrics. Pure functions, no I/O."""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray
from scipy.signal import find_peaks, savgol_filter

from openbikefit_bench.keypoints import Kp

Side = Literal["left", "right"]
FloatArray = NDArray[np.float64]

CONF_THRESHOLD = 0.5
MIN_RPM = 40.0
MAX_RPM = 140.0
# A real knee moves ~4 % of the thigh length per frame at 90 rpm / 30 fps.
JUMP_THRESHOLD_THIGH = 0.25
MAX_GAP_S = 0.1
SMOOTHING_FRACTION_OF_STROKE = 1.0 / 6.0
SMOOTHING_POLYORDER = 3
MIN_STROKES = 3


@dataclass(frozen=True, slots=True)
class Track:
    """Keypoints of one rider over time, canonical schema."""

    ts: FloatArray  # (T,) seconds, from the source timestamps
    xy: FloatArray  # (T, 19, 2) pixels
    conf: FloatArray  # (T, 19)


@dataclass(frozen=True, slots=True)
class LegIds:
    shoulder: Kp
    elbow: Kp
    wrist: Kp
    hip: Kp
    knee: Kp
    ankle: Kp
    heel: Kp
    toe: Kp


LEGS: dict[Side, LegIds] = {
    "left": LegIds(
        Kp.L_SHOULDER, Kp.L_ELBOW, Kp.L_WRIST, Kp.L_HIP, Kp.L_KNEE, Kp.L_ANKLE, Kp.L_HEEL, Kp.L_TOE
    ),
    "right": LegIds(
        Kp.R_SHOULDER, Kp.R_ELBOW, Kp.R_WRIST, Kp.R_HIP, Kp.R_KNEE, Kp.R_ANKLE, Kp.R_HEEL, Kp.R_TOE
    ),
}


def joint_angle(a: FloatArray, b: FloatArray, c: FloatArray) -> FloatArray:
    """Interior angle ABC in degrees (180 = straight). Inputs (..., 2)."""
    ba = a - b
    bc = c - b
    cos = np.sum(ba * bc, axis=-1) / (np.linalg.norm(ba, axis=-1) * np.linalg.norm(bc, axis=-1))
    return np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))


def incline_to_horizontal(lower: FloatArray, upper: FloatArray) -> FloatArray:
    """Angle in degrees of the segment lower→upper above the horizontal (image y points down)."""
    d = upper - lower
    return np.degrees(np.arctan2(-d[..., 1], np.abs(d[..., 0])))


def filmed_side(track: Track) -> Side:
    """The side facing the camera: the leg whose hip/knee/ankle are most confidently seen."""
    left = track.conf[:, [Kp.L_HIP, Kp.L_KNEE, Kp.L_ANKLE]].mean()
    right = track.conf[:, [Kp.R_HIP, Kp.R_KNEE, Kp.R_ANKLE]].mean()
    return "left" if left >= right else "right"


def masked(track: Track, kp: Kp) -> FloatArray:
    """Keypoint positions with low-confidence frames set to NaN."""
    xy = track.xy[:, kp].copy()
    xy[track.conf[:, kp] < CONF_THRESHOLD] = np.nan
    return xy


def fill_short_gaps(ts: FloatArray, values: FloatArray, max_gap_s: float = MAX_GAP_S) -> FloatArray:
    """Linearly interpolate NaN runs shorter than ``max_gap_s``; longer runs stay NaN."""
    out = values.copy()
    valid = ~np.isnan(values)
    if valid.sum() < 2:
        return out
    interp = np.interp(ts, ts[valid], values[valid])
    idx = np.flatnonzero(~valid)
    if idx.size == 0:
        return out
    runs = np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)
    for run in runs:
        start, end = run[0], run[-1]
        if start == 0 or end == len(values) - 1:
            continue
        if ts[end + 1] - ts[start - 1] <= max_gap_s:
            out[run] = interp[run]
    return out


@dataclass(frozen=True, slots=True)
class AngleSeries:
    knee: FloatArray
    hip: FloatArray
    back: FloatArray
    elbow: FloatArray
    ankle: FloatArray  # NaN when the model has no heel/toe


def angle_series(track: Track, side: Side) -> AngleSeries:
    ids = LEGS[side]

    def p(kp: Kp) -> FloatArray:
        return masked(track, kp)

    knee = joint_angle(p(ids.hip), p(ids.knee), p(ids.ankle))
    hip = joint_angle(p(ids.shoulder), p(ids.hip), p(ids.knee))
    back = incline_to_horizontal(p(ids.hip), p(ids.shoulder))
    elbow = joint_angle(p(ids.shoulder), p(ids.elbow), p(ids.wrist))
    ankle = joint_angle(p(ids.knee), p(ids.ankle), p(ids.toe))
    return AngleSeries(*(fill_short_gaps(track.ts, s) for s in (knee, hip, back, elbow, ankle)))


def median_fps(ts: FloatArray) -> float:
    return float(1.0 / np.median(np.diff(ts)))


def stroke_peaks(ts: FloatArray, knee: FloatArray) -> NDArray[np.intp]:
    """Indices of maximal knee extension (bottom dead centre), one per pedal stroke."""
    fps = median_fps(ts)
    min_distance = max(1, int(fps * 60.0 / MAX_RPM))
    filled = np.where(np.isnan(knee), np.nanmedian(knee), knee)
    peaks, _ = find_peaks(filled, distance=min_distance, prominence=15.0)
    if peaks.size >= 2:
        period = np.diff(ts[peaks])
        keep = np.concatenate([[True], period <= 60.0 / MIN_RPM])
        peaks = peaks[keep]
    return peaks[~np.isnan(knee[peaks])]


def refine_peak(knee: FloatArray, i: int) -> float:
    """Sub-frame maximum by fitting a parabola through the peak and its two neighbours."""
    if i <= 0 or i >= len(knee) - 1 or np.isnan(knee[i - 1 : i + 2]).any():
        return float(knee[i])
    y0, y1, y2 = knee[i - 1], knee[i], knee[i + 1]
    denom = y0 - 2.0 * y1 + y2
    if denom == 0:
        return float(y1)
    offset = 0.5 * (y0 - y2) / denom
    return float(y1 - 0.25 * (y0 - y2) * offset)


def smoothing_window(ts: FloatArray, peaks: NDArray[np.intp]) -> int:
    fps = median_fps(ts)
    stroke_s = float(np.median(np.diff(ts[peaks]))) if peaks.size >= 2 else 60.0 / 90.0
    window = round(fps * stroke_s * SMOOTHING_FRACTION_OF_STROKE) | 1
    return max(window, SMOOTHING_POLYORDER + 2 | 1)


def jitter(series: FloatArray, window: int) -> float:
    """Standard deviation of the residual after Savitzky-Golay smoothing, on valid runs only."""
    residuals: list[FloatArray] = []
    valid = ~np.isnan(series)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], valid.view(np.int8), [0]])))
    for start, end in zip(edges[::2], edges[1::2], strict=True):
        chunk = series[start:end]
        if chunk.size > window:
            residuals.append(chunk - savgol_filter(chunk, window, SMOOTHING_POLYORDER))
    if not residuals:
        return float("nan")
    return float(np.std(np.concatenate(residuals)))


def jump_rate(track: Track, side: Side) -> float:
    """Share of frames where the filmed knee jumps implausibly far (often a left/right swap)."""
    ids = LEGS[side]
    knee = masked(track, ids.knee)
    thigh = np.nanmedian(np.linalg.norm(masked(track, ids.hip) - knee, axis=1))
    step = np.linalg.norm(np.diff(knee, axis=0), axis=1)
    valid = ~np.isnan(step)
    if not valid.any() or not np.isfinite(thigh):
        return float("nan")
    return float(np.mean(step[valid] > JUMP_THRESHOLD_THIGH * thigh))


@dataclass(frozen=True, slots=True)
class StabilityReport:
    side: Side
    fps: float
    strokes: int
    cadence_rpm: float
    knee_bdc_deg: float  # median maximal extension
    knee_bdc_sd_deg: float  # stroke-to-stroke repeatability
    knee_tdc_deg: float  # median minimal flexion
    knee_tdc_sd_deg: float
    hip_closed_deg: float
    back_deg: float
    knee_jitter_deg: float
    hip_jitter_deg: float
    ankle_jitter_deg: float
    detection: dict[str, float]  # share of frames with conf >= threshold, filmed side
    jump_rate: float


def stability_report(track: Track, side: Side | None = None) -> StabilityReport:
    side = side or filmed_side(track)
    ids = LEGS[side]
    angles = angle_series(track, side)
    peaks = stroke_peaks(track.ts, angles.knee)
    window = smoothing_window(track.ts, peaks)

    bdc = np.array([refine_peak(angles.knee, int(i)) for i in peaks])
    troughs = [
        int(a + np.nanargmin(angles.knee[a:b]))
        for a, b in itertools.pairwise(peaks.tolist())
        if not np.isnan(angles.knee[a:b]).all()
    ]
    tdc = angles.knee[troughs] if troughs else np.array([np.nan])
    hip_closed = [
        float(np.nanmin(angles.hip[a:b]))
        for a, b in itertools.pairwise(peaks.tolist())
        if not np.isnan(angles.hip[a:b]).all()
    ]
    enough = peaks.size >= MIN_STROKES

    def sd(x: FloatArray) -> float:
        return float(np.nanstd(x, ddof=1)) if enough and np.sum(~np.isnan(x)) > 1 else float("nan")

    def med(x: FloatArray | list[float]) -> float:
        arr = np.asarray(x, dtype=np.float64)
        return float(np.nanmedian(arr)) if enough and np.any(~np.isnan(arr)) else float("nan")

    detection = {
        kp.name.lower(): float(np.mean(track.conf[:, kp] >= CONF_THRESHOLD))
        for kp in (
            ids.shoulder,
            ids.elbow,
            ids.wrist,
            ids.hip,
            ids.knee,
            ids.ankle,
            ids.heel,
            ids.toe,
        )
    }
    cadence = 60.0 / float(np.median(np.diff(track.ts[peaks]))) if peaks.size >= 2 else float("nan")
    return StabilityReport(
        side=side,
        fps=median_fps(track.ts),
        strokes=int(peaks.size),
        cadence_rpm=cadence,
        knee_bdc_deg=med(bdc),
        knee_bdc_sd_deg=sd(bdc),
        knee_tdc_deg=med(tdc),
        knee_tdc_sd_deg=sd(tdc),
        hip_closed_deg=med(hip_closed),
        back_deg=float(np.nanmedian(angles.back))
        if np.any(~np.isnan(angles.back))
        else float("nan"),
        knee_jitter_deg=jitter(angles.knee, window),
        hip_jitter_deg=jitter(angles.hip, window),
        ankle_jitter_deg=jitter(angles.ankle, window),
        detection=detection,
        jump_rate=jump_rate(track, side),
    )
