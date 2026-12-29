"""Keypoint tracks over time: cleaning, joint-angle series, pedal strokes, smoothing, sync.

Time always comes from ``ts`` (the source clock), never from frame indices or an assumed fps:
phone videos often have a variable frame rate (ARCHITECTURE.md §7).
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.signal import find_peaks as _scipy_find_peaks  # pyright: ignore[reportUnknownVariableType]
from scipy.signal import savgol_filter as _scipy_savgol  # pyright: ignore[reportUnknownVariableType]

from openbikefit.domain.errors import InsufficientDataError, InvalidTrackError
from openbikefit.domain.geometry import incline_to_horizontal, joint_angle
from openbikefit.domain.skeleton import LEGS, NUM_KEYPOINTS, Kp, Pose, Side

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.intp]

CONF_THRESHOLD = 0.5
MIN_RPM = 40.0
MAX_RPM = 140.0
STROKE_PROMINENCE_DEG = 15.0
MAX_GAP_S = 0.1
SMOOTHING_FRACTION_OF_STROKE = 1.0 / 6.0
SMOOTHING_POLYORDER = 3
DEFAULT_STROKE_S = 60.0 / 90.0
# A real knee moves about 4 % of the thigh length per frame at 90 rpm and 30 fps.
JUMP_THRESHOLD_THIGH = 0.25
CYCLE_HARMONICS = 3  # of the pedalling: enough for the smooth movement of the hip
CYCLE_MIN_SAMPLES = 60
OUTLIER_MEDIANS = 6.0  # about 4 standard deviations of normal noise


def savgol_filter(values: FloatArray, window: int, polyorder: int) -> FloatArray:
    """Typed wrapper of :func:`scipy.signal.savgol_filter`."""
    out: FloatArray = np.asarray(_scipy_savgol(values, window, polyorder), dtype=np.float64)  # pyright: ignore[reportUnknownArgumentType]
    return out


def find_peaks(values: FloatArray, distance: int, prominence: float) -> IntArray:
    """Typed wrapper of :func:`scipy.signal.find_peaks` (indices only)."""
    peaks, _ = _scipy_find_peaks(values, distance=distance, prominence=prominence)  # pyright: ignore[reportUnknownVariableType]
    return np.asarray(peaks, dtype=np.intp)  # pyright: ignore[reportUnknownArgumentType]


@dataclass(frozen=True, slots=True)
class Track:
    """Keypoints of one rider over time, canonical schema."""

    ts: FloatArray  # (T,) seconds, source clock, strictly increasing
    xy: FloatArray  # (T, 19, 2) pixels, undistorted
    conf: FloatArray  # (T, 19)

    def __post_init__(self) -> None:
        t = self.ts.shape[0]
        if self.ts.ndim != 1:
            raise InvalidTrackError("ts must be one-dimensional")
        if self.xy.shape != (t, NUM_KEYPOINTS, 2) or self.conf.shape != (t, NUM_KEYPOINTS):
            raise InvalidTrackError(
                f"shape mismatch: ts {self.ts.shape}, xy {self.xy.shape}, conf {self.conf.shape}"
            )
        if t > 1 and not np.all(np.diff(self.ts) > 0):
            raise InvalidTrackError("timestamps must be strictly increasing")

    def __len__(self) -> int:
        return int(self.ts.shape[0])

    @property
    def duration_s(self) -> float:
        return float(self.ts[-1] - self.ts[0]) if len(self) > 1 else 0.0

    @staticmethod
    def from_poses(ts: list[float], poses: list[Pose]) -> Track:
        if len(ts) != len(poses):
            raise InvalidTrackError("one timestamp per pose is required")
        if not poses:
            return Track(
                ts=np.zeros(0),
                xy=np.zeros((0, NUM_KEYPOINTS, 2)),
                conf=np.zeros((0, NUM_KEYPOINTS)),
            )
        return Track(
            ts=np.asarray(ts, dtype=np.float64),
            xy=np.stack([p.xy for p in poses]),
            conf=np.stack([p.conf for p in poses]),
        )

    def pose(self, i: int) -> Pose:
        return Pose(xy=self.xy[i].copy(), conf=self.conf[i].copy())


def median_fps(ts: FloatArray) -> float:
    if ts.size < 2:
        raise InsufficientDataError("at least two frames are needed to estimate the frame rate")
    return float(1.0 / np.median(np.diff(ts)))


def filmed_side(track: Track) -> Side:
    """The side facing the camera: the leg whose hip, knee and ankle are most confidently seen."""
    left = track.conf[:, [Kp.L_HIP, Kp.L_KNEE, Kp.L_ANKLE]].mean() if len(track) else 0.0
    right = track.conf[:, [Kp.R_HIP, Kp.R_KNEE, Kp.R_ANKLE]].mean() if len(track) else 0.0
    return "left" if left >= right else "right"


def masked(track: Track, kp: Kp, min_conf: float = CONF_THRESHOLD) -> FloatArray:
    """Positions of ``kp`` with low-confidence frames set to NaN."""
    xy = track.xy[:, kp].copy()
    xy[track.conf[:, kp] < min_conf] = np.nan
    return xy


def fill_short_gaps(ts: FloatArray, values: FloatArray, max_gap_s: float = MAX_GAP_S) -> FloatArray:
    """Linearly interpolate interior NaN runs spanning at most ``max_gap_s``; others stay NaN."""
    out = values.copy()
    valid = ~np.isnan(values)
    if valid.sum() < 2:
        return out
    missing = np.flatnonzero(~valid)
    if missing.size == 0:
        return out
    interp = np.interp(ts, ts[valid], values[valid])
    for run in np.split(missing, np.flatnonzero(np.diff(missing) > 1) + 1):
        start, end = int(run[0]), int(run[-1])
        if start == 0 or end == len(values) - 1:
            continue
        if ts[end + 1] - ts[start - 1] <= max_gap_s:
            out[run] = interp[run]
    return out


@dataclass(frozen=True, slots=True)
class AngleSeries:
    """Joint angles of the filmed side over time, in degrees (interior angles)."""

    side: Side
    ts: FloatArray
    knee: FloatArray  # hip-knee-ankle, 180 = straight leg
    hip: FloatArray  # shoulder-hip-knee
    back: FloatArray  # torso above horizontal
    elbow: FloatArray  # shoulder-elbow-wrist
    ankle: FloatArray  # knee-ankle-toe; NaN when the model has no toe
    shoulder: FloatArray  # hip-shoulder-wrist: how far the arms reach
    foot: FloatArray  # shin (ankle to knee) against the sole (heel to toe); larger = toes down


def angle_series(track: Track, side: Side, min_conf: float = CONF_THRESHOLD) -> AngleSeries:
    ids = LEGS[side]

    def p(kp: Kp) -> FloatArray:
        return masked(track, kp, min_conf)

    raw = (
        joint_angle(p(ids.hip), p(ids.knee), p(ids.ankle)),
        joint_angle(p(ids.shoulder), p(ids.hip), p(ids.knee)),
        incline_to_horizontal(p(ids.hip), p(ids.shoulder)),
        joint_angle(p(ids.shoulder), p(ids.elbow), p(ids.wrist)),
        joint_angle(p(ids.knee), p(ids.ankle), p(ids.toe)),
        joint_angle(p(ids.hip), p(ids.shoulder), p(ids.wrist)),
        joint_angle(p(ids.knee), p(ids.ankle), p(ids.ankle) + p(ids.toe) - p(ids.heel)),
    )
    knee, hip, back, elbow, ankle, shoulder, foot = (fill_short_gaps(track.ts, s) for s in raw)
    return AngleSeries(side, track.ts, knee, hip, back, elbow, ankle, shoulder, foot)


def stroke_peaks(ts: FloatArray, knee: FloatArray) -> IntArray:
    """Indices of maximal knee extension (bottom dead centre), one per pedal stroke.

    Peaks must stand out by ``STROKE_PROMINENCE_DEG`` and be spaced by a period compatible with
    a cadence between ``MIN_RPM`` and ``MAX_RPM``.
    """
    if ts.size < 3 or np.all(np.isnan(knee)):
        return np.zeros(0, dtype=np.intp)
    fps = median_fps(ts)
    min_distance = max(1, int(fps * 60.0 / MAX_RPM))
    filled = np.where(np.isnan(knee), np.nanmedian(knee), knee)
    peaks = find_peaks(filled, distance=min_distance, prominence=STROKE_PROMINENCE_DEG)
    peaks = peaks[~np.isnan(knee[peaks])]
    if peaks.size >= 2:
        periods = np.diff(ts[peaks])
        keep = np.concatenate([[True], periods <= 60.0 / MIN_RPM])
        peaks = peaks[keep]
    return peaks


def refine_peak(values: FloatArray, i: int) -> float:
    """Sub-frame maximum: vertex of the parabola through the peak and its two neighbours."""
    if i <= 0 or i >= len(values) - 1 or np.isnan(values[i - 1 : i + 2]).any():
        return float(values[i])
    y0, y1, y2 = float(values[i - 1]), float(values[i]), float(values[i + 1])
    denom = y0 - 2.0 * y1 + y2
    if denom == 0.0:
        return y1
    offset = 0.5 * (y0 - y2) / denom
    return y1 - 0.25 * (y0 - y2) * offset


def stroke_troughs(values: FloatArray, peaks: IntArray) -> IntArray:
    """Index of the minimum between consecutive peaks (top dead centre for the knee)."""
    out = [
        int(a + np.nanargmin(values[a:b]))
        for a, b in itertools.pairwise(peaks)
        if not np.isnan(values[a:b]).all()
    ]
    return np.asarray(out, dtype=np.intp)


def cyclic_travel(ts: FloatArray, values: FloatArray, peaks: IntArray) -> float:
    """Peak-to-peak of the part of ``values`` that repeats at every stroke.

    A plain maximum minus minimum grows with the keypoint noise (about 4 mm for 2 mm of noise),
    as much as the movement itself. Here slow drift is removed first (the mean of each stroke),
    then a few harmonics of the pedalling are fitted over all strokes: the noise averages out.
    """
    if peaks.size < 2:
        return float("nan")
    phase = np.interp(ts, ts[peaks], np.arange(peaks.size), left=np.nan, right=np.nan)
    ok = ~np.isnan(phase) & ~np.isnan(values)
    centres: list[float] = []
    means: list[float] = []
    for i in range(peaks.size - 1):
        stroke = ok & (phase >= i) & (phase < i + 1)
        if stroke.any():
            centres.append(i + 0.5)
            means.append(float(values[stroke].mean()))
    if not means or ok.sum() < CYCLE_MIN_SAMPLES:
        return float("nan")
    x = 2.0 * np.pi * phase[ok]
    y = values[ok] - np.interp(phase[ok], centres, means)

    def basis(angle: FloatArray) -> FloatArray:
        waves = [f(k * angle) for k in range(1, CYCLE_HARMONICS + 1) for f in (np.cos, np.sin)]
        return np.stack([np.ones_like(angle), *waves], axis=1)

    design = basis(x)
    coefficients = np.linalg.lstsq(design, y, rcond=None)[0]
    residual = np.abs(y - design @ coefficients)
    kept = residual <= OUTLIER_MEDIANS * np.median(residual) + np.finfo(np.float64).eps
    if kept.sum() >= CYCLE_MIN_SAMPLES:  # a jumping keypoint must not bend the cycle
        coefficients = np.linalg.lstsq(design[kept], y[kept], rcond=None)[0]
    cycle = basis(np.linspace(0.0, 2.0 * np.pi, 180, endpoint=False)) @ coefficients
    return float(np.ptp(cycle))


def cadence_rpm(ts: FloatArray, peaks: IntArray) -> float:
    if peaks.size < 2:
        return float("nan")
    return 60.0 / float(np.median(np.diff(ts[peaks])))


def smoothing_window(ts: FloatArray, peaks: IntArray) -> int:
    """Savitzky-Golay window: about one sixth of a pedal stroke, odd, above the poly order."""
    fps = median_fps(ts)
    stroke_s = float(np.median(np.diff(ts[peaks]))) if peaks.size >= 2 else DEFAULT_STROKE_S
    window = round(fps * stroke_s * SMOOTHING_FRACTION_OF_STROKE) | 1
    return max(window, (SMOOTHING_POLYORDER + 2) | 1)


def smooth(values: FloatArray, window: int) -> FloatArray:
    """Savitzky-Golay smoothing of each valid run long enough; other samples are left as is."""
    out = values.copy()
    for start, end in _valid_runs(values):
        if end - start > window:
            out[start:end] = savgol_filter(values[start:end], window, SMOOTHING_POLYORDER)
    return out


def jitter(values: FloatArray, window: int) -> float:
    """Standard deviation of the residual after smoothing, on valid runs only."""
    residuals = [
        values[s:e] - savgol_filter(values[s:e], window, SMOOTHING_POLYORDER)
        for s, e in _valid_runs(values)
        if e - s > window
    ]
    if not residuals:
        return float("nan")
    return float(np.std(np.concatenate(residuals)))


def jump_rate(track: Track, side: Side) -> float:
    """Share of frames where the filmed knee jumps implausibly far (often a left/right swap)."""
    ids = LEGS[side]
    knee = masked(track, ids.knee)
    thighs = np.linalg.norm(masked(track, ids.hip) - knee, axis=1)
    if len(track) < 2 or np.all(np.isnan(thighs)):
        return float("nan")
    thigh = float(np.nanmedian(thighs))
    step = np.linalg.norm(np.diff(knee, axis=0), axis=1)
    valid = ~np.isnan(step)
    if not valid.any():
        return float("nan")
    return float(np.mean(step[valid] > JUMP_THRESHOLD_THIGH * thigh))


def _valid_runs(values: FloatArray) -> list[tuple[int, int]]:
    valid = (~np.isnan(values)).astype(np.int8)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], valid, [0]])))
    return [(int(s), int(e)) for s, e in zip(edges[::2], edges[1::2], strict=True)]


class OneEuroFilter:
    """Low-latency adaptive low-pass filter for live values (Casiez et al., CHI 2012).

    Smooths heavily when the signal is slow and lightly when it moves fast. Time comes from the
    caller (source timestamps).
    """

    def __init__(self, min_cutoff_hz: float = 1.0, beta: float = 0.05, d_cutoff_hz: float = 1.0):
        self._min_cutoff = min_cutoff_hz
        self._beta = beta
        self._d_cutoff = d_cutoff_hz
        self._x: float | None = None
        self._dx = 0.0
        self._t: float | None = None

    @staticmethod
    def _alpha(cutoff_hz: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * cutoff_hz)
        return 1.0 / (1.0 + tau / dt)

    def reset(self) -> None:
        self._x, self._t, self._dx = None, None, 0.0

    def __call__(self, t: float, x: float) -> float:
        if math.isnan(x):
            return self._x if self._x is not None else x
        if self._x is None or self._t is None or t <= self._t:
            self._x, self._t = x, t
            return x
        dt = t - self._t
        dx = (x - self._x) / dt
        a_d = self._alpha(self._d_cutoff, dt)
        self._dx = a_d * dx + (1.0 - a_d) * self._dx
        cutoff = self._min_cutoff + self._beta * abs(self._dx)
        a = self._alpha(cutoff, dt)
        self._x = a * x + (1.0 - a) * self._x
        self._t = t
        return self._x


def phase_offset_s(
    ts_a: FloatArray,
    signal_a: FloatArray,
    ts_b: FloatArray,
    signal_b: FloatArray,
    max_offset_s: float = 2.0,
    resample_hz: float = 120.0,
) -> float:
    """Time offset to add to stream B so that it lines up with stream A (multi-view sync).

    Both signals (typically the ankle's vertical position) are resampled on a common grid,
    normalised, and cross-correlated within ``±max_offset_s`` (ARCHITECTURE.md §8).
    """
    start = max(float(ts_a[0]), float(ts_b[0]))
    end = min(float(ts_a[-1]), float(ts_b[-1]))
    if end - start < 2.0 * max_offset_s:
        raise InsufficientDataError("the streams overlap too little to be synchronised")
    grid = np.arange(start, end, 1.0 / resample_hz)

    def prepare(ts: FloatArray, s: FloatArray) -> FloatArray:
        ok = ~np.isnan(s)
        if ok.sum() < 2:
            raise InsufficientDataError("a stream has no usable samples")
        r = np.interp(grid, ts[ok], s[ok])
        std = float(r.std())
        return (r - r.mean()) / std if std > 0 else r - r.mean()

    a, b = prepare(ts_a, signal_a), prepare(ts_b, signal_b)
    max_lag = int(max_offset_s * resample_hz)
    lags = np.arange(-max_lag, max_lag + 1)
    n = grid.size
    scores = np.array(
        [
            float(np.dot(a[max(0, lag) : n + min(0, lag)], b[max(0, -lag) : n - max(0, lag)]))
            / (n - abs(int(lag)))
            for lag in lags
        ]
    )
    best = int(lags[int(np.argmax(scores))])
    return best / resample_hz
