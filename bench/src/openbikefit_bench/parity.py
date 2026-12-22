"""Parity of the reference analysis: GPU against CPU, with the engine's own processors (#47).

The GPU joins the analysis that produces recommendations only for (provider, model) pairs
measured here and committed as ``bench/results/parity__<model>__<device>.json`` with a passing
verdict (``REFERENCE_VALIDATED`` in the engine; a test checks the file).

Three runs on the same frames, every one in FP32 with the detector on every frame:
- ``cpu``: the CPU with 2 threads (the engine's former setting), the baseline;
- ``cpu_threads``: the CPU with the reference thread count. Its gap to the baseline is the
  noise floor: changing the thread count already changes the order of float reductions;
- ``gpu``, then ``gpu_repeat``: the GPU twice (is it deterministic run to run?).

Gaps are judged against fixed limits, raised to ``FLOOR_FACTOR`` times the noise floor when
the floor is larger. Keypoints are compared in thigh lengths, not pixels: one SimCC bin
(0.5 crop pixel) is already 2-3 source pixels for a rider in 1080p.

Usage (PowerShell, at the root of the repository, Zwift closed), see bench/README.md:
    $env:PYTHONPATH = "engine\\src"; bench\\.venv-dml\\Scripts\\python -m openbikefit_bench.parity --device dml
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import platform
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from itertools import chain
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray
from openbikefit.adapters.inference.factory import build_processor
from openbikefit.adapters.inference.onnx import CPU_THREADS, make_session
from openbikefit.adapters.inference.providers import REFERENCE_VALIDATED, reference_cpu_threads
from openbikefit.adapters.inference.registry import ModelRegistry
from openbikefit.adapters.profiles.catalog import ProfileCatalog
from openbikefit.application.pipeline import instant_angles
from openbikefit.application.ports import Frame
from openbikefit.domain.analysis import analyze
from openbikefit.domain.kinematics import CONF_THRESHOLD, Track
from openbikefit.domain.skeleton import LEGS, Pose

from openbikefit_bench.runtime import (
    PROVIDERS,
    Device,
    ensure_gpu_free,
    fingerprint,
    lower_priority,
)

log = logging.getLogger("obf-bench.parity")

ROOT = Path(__file__).resolve().parents[3]
RESULTS = ROOT / "bench" / "results"
MODELS = ROOT / "bench" / "data" / "models"
MANIFEST = ROOT / "models" / "manifest.json"
ZENODO_IMAGES = ROOT / "bench" / "data" / "zenodo-cycling-pose" / "images" / "default"
DEFAULT_MODEL = "rtmpose-m-halpe26"

BASELINE_THREADS = 2
WARMUP_ITERATIONS = 20
GPU_QUERY_TIMEOUT_S = 10.0

# Acceptance limits (GPU against the CPU baseline). Well below the model's own variation:
# perturbation SD 0.6°, stroke to stroke 0.2°, error against annotations 2-8° (spike S7).
DETECTION_AGREEMENT_MIN = 0.995
KEYPOINT_P99_MAX_THIGH = 0.02  # about two SimCC bins for a rider filling a 1080p frame
ANGLE_P95_MAX_DEG = 0.3
ANGLE_P99_MAX_DEG = 1.0
METRIC_MAX_DEG = 0.3  # each angle reported by the analysis (with --video)
METRIC_MAX_MM = 1.0
FLOOR_FACTOR = 2.0  # a limit is never below twice the CPU-vs-CPU noise floor

ANGLES = ("knee_flexion", "hip_angle", "back_angle", "elbow_flexion", "ankle_angle")


# --- comparison (pure) -----------------------------------------------------------------------


def _side(pose: Pose) -> str:
    def score(side: str) -> float:
        ids = LEGS[side]  # type: ignore[index]
        return float(pose.conf[[ids.hip, ids.knee, ids.ankle]].mean())

    return "left" if score("left") >= score("right") else "right"


def keypoint_gaps(base: Pose, other: Pose, min_conf: float) -> tuple[NDArray[np.float64], float]:
    """Distance of each keypoint confident on both sides (px), and the base's thigh length."""
    both = (base.conf >= min_conf) & (other.conf >= min_conf)
    gaps = np.linalg.norm(base.xy[both] - other.xy[both], axis=1)
    ids = LEGS[_side(base)]  # type: ignore[index]
    hip, knee = base.point(ids.hip, min_conf), base.point(ids.knee, min_conf)
    thigh = float(np.linalg.norm(hip - knee))
    return gaps.astype(np.float64), thigh


def angle_gaps(base: Pose, other: Pose, min_conf: float) -> dict[str, float]:
    """Per-frame angle gaps on the base's filmed side; NaN when either cannot measure it."""
    side = _side(base)
    a = instant_angles(base, side, min_conf)  # type: ignore[arg-type]
    b = instant_angles(other, side, min_conf)  # type: ignore[arg-type]
    return {name: abs(a[name] - b[name]) for name in ANGLES}


def _stats(values: list[float], *quantiles: int) -> dict[str, float | None]:
    clean = np.array([v for v in values if np.isfinite(v)])
    out: dict[str, float | None] = {"n": float(clean.size)}
    for q in quantiles:
        out[f"p{q}"] = float(np.percentile(clean, q)) if clean.size else None
    out["max"] = float(clean.max()) if clean.size else None
    return out


@dataclass
class Comparison:
    frames: int
    detection_agreement: float
    detection_disagreements: list[int]
    keypoint_px: dict[str, float | None]
    keypoint_thigh: dict[str, float | None]
    angles_deg: dict[str, dict[str, float | None]]
    angle_validity_disagreements: int


def compare(base: list[Pose | None], other: list[Pose | None], min_conf: float) -> Comparison:
    """Gaps of ``other`` against ``base``, frame by frame (None = no rider detected)."""
    if len(base) != len(other):
        raise ValueError("both runs must cover the same frames")
    disagreements = [i for i, (a, b) in enumerate(zip(base, other)) if (a is None) != (b is None)]
    px: list[float] = []
    thigh: list[float] = []
    angles: dict[str, list[float]] = {name: [] for name in ANGLES}
    validity = 0
    for a, b in zip(base, other):
        if a is None or b is None:
            continue
        gaps, length = keypoint_gaps(a, b, min_conf)
        px.extend(gaps.tolist())
        if np.isfinite(length) and length > 0:
            thigh.extend((gaps / length).tolist())
        for name, gap in angle_gaps(a, b, min_conf).items():
            angles[name].append(gap)
            if np.isnan(gap):
                validity += _valid_on_one_side(a, b, name, min_conf)
    frames = len(base)
    return Comparison(
        frames=frames,
        detection_agreement=1.0 - len(disagreements) / frames if frames else 1.0,
        detection_disagreements=disagreements,
        keypoint_px=_stats(px, 50, 99),
        keypoint_thigh=_stats(thigh, 50, 99),
        angles_deg={name: _stats(values, 95, 99) for name, values in angles.items()},
        angle_validity_disagreements=validity,
    )


def _valid_on_one_side(a: Pose, b: Pose, name: str, min_conf: float) -> int:
    side = _side(a)
    va = np.isfinite(instant_angles(a, side, min_conf)[name])  # type: ignore[arg-type]
    vb = np.isfinite(instant_angles(b, side, min_conf)[name])  # type: ignore[arg-type]
    return int(va != vb)


@dataclass(frozen=True)
class Limits:
    detection_agreement_min: float
    keypoint_p99_thigh_max: float
    angle_p95_max_deg: float
    angle_p99_max_deg: float


def limits_from_floor(floor: Comparison) -> Limits:
    """The fixed limits, raised to ``FLOOR_FACTOR`` × the CPU-vs-CPU noise floor if larger."""

    def raised(limit: float, measured: float | None) -> float:
        return max(limit, FLOOR_FACTOR * measured) if measured is not None else limit

    worst_p95 = max((a["p95"] or 0.0 for a in floor.angles_deg.values()), default=0.0)
    worst_p99 = max((a["p99"] or 0.0 for a in floor.angles_deg.values()), default=0.0)
    lost = 1.0 - floor.detection_agreement
    return Limits(
        detection_agreement_min=min(DETECTION_AGREEMENT_MIN, 1.0 - FLOOR_FACTOR * lost),
        keypoint_p99_thigh_max=raised(KEYPOINT_P99_MAX_THIGH, floor.keypoint_thigh["p99"]),
        angle_p95_max_deg=raised(ANGLE_P95_MAX_DEG, worst_p95),
        angle_p99_max_deg=raised(ANGLE_P99_MAX_DEG, worst_p99),
    )


def check(name: str, c: Comparison, limits: Limits) -> list[str]:
    """The limits ``c`` exceeds, as readable failures (empty = within limits)."""
    failures: list[str] = []
    if c.detection_agreement < limits.detection_agreement_min:
        failures.append(
            f"{name}: detection agreement {c.detection_agreement:.4f} "
            f"< {limits.detection_agreement_min:.4f} (frames {c.detection_disagreements[:20]})"
        )
    p99 = c.keypoint_thigh["p99"]
    if p99 is not None and p99 > limits.keypoint_p99_thigh_max:
        failures.append(
            f"{name}: keypoint gap p99 {p99:.4f} thigh > {limits.keypoint_p99_thigh_max:.4f}"
        )
    for angle, s in c.angles_deg.items():
        if s["p95"] is not None and s["p95"] > limits.angle_p95_max_deg:
            failures.append(
                f"{name}: {angle} p95 {s['p95']:.3f}° > {limits.angle_p95_max_deg:.3f}°"
            )
        if s["p99"] is not None and s["p99"] > limits.angle_p99_max_deg:
            failures.append(
                f"{name}: {angle} p99 {s['p99']:.3f}° > {limits.angle_p99_max_deg:.3f}°"
            )
    return failures


@dataclass
class AnalysisComparison:
    """With --video: the analysis the user would get, CPU against GPU."""

    metric_gaps: dict[str, dict[str, Any]] = field(default_factory=dict)
    advice_cpu: list[str] = field(default_factory=list)
    advice_gpu: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def compare_analyses(cpu: Any, gpu: Any) -> AnalysisComparison:
    """Gaps of every reported metric; advice may differ only at a rule's boundary.

    An advice that flips while every metric stays within its limit sits on a boundary: it is
    reported as a note, not a failure.
    """
    out = AnalysisComparison()
    for name, a in cpu.metrics.items():
        b = gpu.metrics.get(name)
        if b is None:
            out.failures.append(f"metric {name} missing on the GPU")
            continue
        gap = abs(a.median - b.median)
        limit = {"deg": METRIC_MAX_DEG, "mm": METRIC_MAX_MM}.get(a.unit)
        out.metric_gaps[name] = {"unit": a.unit, "cpu": a.median, "gpu": b.median, "gap": gap}
        if limit is not None and np.isfinite(gap) and gap > limit:
            out.failures.append(f"metric {name}: gap {gap:.3f} {a.unit} > {limit} {a.unit}")
        if np.isfinite(a.median) != np.isfinite(b.median):
            out.failures.append(f"metric {name}: measured on one side only")

    def advice(result: Any) -> list[str]:
        return sorted(f"{r.kind}:{r.direction}:{r.rationale}" for r in result.recommendations)

    out.advice_cpu, out.advice_gpu = advice(cpu), advice(gpu)
    if out.advice_cpu != out.advice_gpu:
        note = f"advice differs at a boundary: CPU {out.advice_cpu}, GPU {out.advice_gpu}"
        (out.notes if not out.failures else out.failures).append(note)
    return out


# --- running the engine's processors ---------------------------------------------------------


@dataclass
class Timings:
    """Milliseconds per frame, after warm-up."""

    total: list[float] = field(default_factory=list)
    sessions: dict[str, list[float]] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        def ms(values: list[float]) -> dict[str, float | None]:
            arr = np.array(values)
            if not arr.size:
                return {"median": None, "p95": None}
            return {"median": float(np.median(arr)), "p95": float(np.percentile(arr, 95))}

        total = np.array(self.total)
        per_session = {name: ms(values) for name, values in self.sessions.items()}
        in_sessions = sum(np.array(v) for v in self.sessions.values()) if self.sessions else None
        rest = (total - in_sessions).tolist() if in_sessions is not None else []
        return {
            "total": ms(self.total),
            "fps_sustained": float(1000.0 / total.mean()) if total.size else None,
            "sessions": per_session,
            "pre_post_processing": ms(rest),
            "includes": "pre- and post-processing, detector on every frame",
        }


class _TimedSession:
    """An InferenceSession whose ``run`` time is recorded under the model's name."""

    def __init__(self, inner: Any, name: str, timings: Callable[[], Timings | None]) -> None:
        self._inner = inner
        self._name = name
        self._timings = timings

    def __getattr__(self, attr: str) -> Any:
        return getattr(self._inner, attr)

    def run(self, outputs: Any, feeds: Any) -> Any:
        start = time.perf_counter()
        result = self._inner.run(outputs, feeds)
        timings = self._timings()
        if timings is not None:
            timings.sessions.setdefault(self._name, []).append(
                (time.perf_counter() - start) * 1000.0
            )
        return result


@dataclass
class Run:
    name: str
    provider: str
    threads: int
    poses: list[Pose | None] = field(default_factory=list)
    timings: Timings = field(default_factory=Timings)
    used: str = ""  # provider the processor actually ran on


def build(model_id: str, models_dir: Path, run: Run, recording: list[Timings | None]) -> Any:
    def session(path: Path, providers: list[str]) -> Any:
        inner = make_session(path, providers, threads=run.threads)
        name = path.relative_to(models_dir).parts[0]  # the model id: every file is end2end.onnx
        return _TimedSession(inner, name, lambda: recording[0])

    registry = ModelRegistry(MANIFEST, models_dir)
    preferred = (
        (run.provider, PROVIDERS["cpu"]) if run.provider != PROVIDERS["cpu"] else (run.provider,)
    )
    processor = build_processor(
        registry, model_id, preferred, detect_every=1, session_maker=session
    )
    run.used = processor.info.provider
    return processor


def image_frames(images: Path, limit: int | None) -> Iterator[tuple[int, np.ndarray]]:
    paths = sorted(p for p in images.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg"))
    for i, path in enumerate(paths[:limit]):
        image = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"unreadable image {path}")
        yield i, image


def video_frames(video: Path, limit: int | None) -> Iterator[tuple[int, np.ndarray]]:
    cap = cv2.VideoCapture(str(video))
    try:
        i = 0
        while limit is None or i < limit:
            ok, image = cap.read()
            if not ok:
                return
            yield i, image
            i += 1
    finally:
        cap.release()


def measure(
    run: Run,
    processor: Any,
    frames: Callable[[], Iterator[tuple[int, np.ndarray]]],
    recording: list[Timings | None],
    decode_ms: list[float] | None = None,
) -> None:
    """Every frame through ``processor``, after ``WARMUP_ITERATIONS`` on the first one."""
    iterator = frames()
    first = next(iterator, None)
    if first is None:
        raise ValueError("no frame to measure")
    recording[0] = None
    for _ in range(WARMUP_ITERATIONS):
        processor.reset()
        processor.process(Frame(first[1], 0.0, 0.0, "parity", 0))
    recording[0] = run.timings
    start = time.perf_counter()
    for i, image in chain([first], iterator):
        if decode_ms is not None:
            decode_ms.append((time.perf_counter() - start) * 1000.0)
        processor.reset()  # still images are unrelated; the detector runs every frame anyway
        t0 = time.perf_counter()
        run.poses.append(processor.process(Frame(image, i / 30.0, 0.0, "parity", i)))
        run.timings.total.append((time.perf_counter() - t0) * 1000.0)
        start = time.perf_counter()
    recording[0] = None
    log.info("%s on %s: %d frames", run.name, run.used, len(run.poses))


def gpu_adapters() -> list[dict[str, str]]:
    """Name and driver version of each display adapter (Windows); empty elsewhere."""
    if platform.system() != "Windows":
        return []
    command = (
        "Get-CimInstance Win32_VideoController | "
        "ForEach-Object { $_.Name + '|' + $_.DriverVersion }"
    )
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=GPU_QUERY_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("could not list display adapters: %s", e)
        return []
    adapters = []
    for line in done.stdout.splitlines():
        if "|" in line:
            name, driver = line.strip().split("|", 1)
            adapters.append({"name": name, "driver": driver})
    return adapters


def dedicated_gpu_memory_mb() -> float | None:
    """Dedicated video memory used by this process now (Windows performance counter)."""
    if platform.system() != "Windows":
        return None
    counter = rf"\GPU Process Memory(pid_{os.getpid()}*)\Dedicated Usage"
    command = (
        f"(Get-Counter '{counter}' -ErrorAction SilentlyContinue).CounterSamples | "
        "Measure-Object -Property CookedValue -Sum | ForEach-Object { $_.Sum }"
    )
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=GPU_QUERY_TIMEOUT_S,
            check=False,
        )
        return round(float(done.stdout.strip()) / 2**20, 1)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_parity(
    device: Device,
    model_id: str,
    images: Path,
    video: Path | None,
    limit: int | None,
    threads: int,
    models_dir: Path,
) -> tuple[Path, bool]:
    if device == "cpu":
        raise ValueError("parity compares a GPU with the CPU: choose --device dml or cuda")
    ensure_gpu_free()
    lower_priority()
    provider = PROVIDERS[device]

    def frames() -> Iterator[tuple[int, np.ndarray]]:
        return video_frames(video, limit) if video else image_frames(images, limit)

    recording: list[Timings | None] = [None]
    decode_ms: list[float] = []
    runs = {
        "cpu": Run("cpu", PROVIDERS["cpu"], BASELINE_THREADS),
        "cpu_threads": Run("cpu_threads", PROVIDERS["cpu"], threads),
        "gpu": Run("gpu", provider, threads),
    }
    for name, run in runs.items():
        processor = build(model_id, models_dir, run, recording)
        if name == "gpu" and run.used != provider:
            raise RuntimeError(f"{provider} did not open (the model runs on {run.used})")
        measure(run, processor, frames, recording, decode_ms if name == "cpu" else None)
        if name == "gpu":
            memory = dedicated_gpu_memory_mb()
            repeat = Run("gpu_repeat", provider, threads, used=run.used)
            measure(repeat, processor, frames, recording)
        del processor

    floor = compare(runs["cpu"].poses, runs["cpu_threads"].poses, CONF_THRESHOLD)
    gpu = compare(runs["cpu"].poses, runs["gpu"].poses, CONF_THRESHOLD)
    determinism = compare(runs["gpu"].poses, repeat.poses, CONF_THRESHOLD)
    limits = limits_from_floor(floor)
    failures = check("gpu", gpu, limits) + check("gpu_repeat", determinism, limits)
    notes: list[str] = []
    analysis: AnalysisComparison | None = None
    if video is not None:
        analysis = _compare_video_analyses(runs["cpu"].poses, runs["gpu"].poses, video)
        failures += analysis.failures
        notes += analysis.notes
    passed = not failures

    result = {
        "bench": "parity",
        "issue": 47,
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": model_id,
        "device": device,
        "provider": provider,
        "input": _describe_input(images, video, len(runs["cpu"].poses)),
        "hardware": {
            **fingerprint(device),
            "intra_op_threads": {"cpu": BASELINE_THREADS, "cpu_threads": threads, "gpu": threads},
            "gpus": gpu_adapters(),
            "gpu_dedicated_memory_mb": memory,
        },
        "already_validated": sorted(f"{p}:{m}" for p, m in REFERENCE_VALIDATED),
        "limits": asdict(limits),
        "comparisons": {
            "cpu_threads_vs_cpu (noise floor)": asdict(floor),
            "gpu_vs_cpu": asdict(gpu),
            "gpu_repeat_vs_gpu (determinism)": asdict(determinism),
        },
        "analysis": asdict(analysis) if analysis is not None else None,
        "timings_ms": {
            "decode": {"median": float(np.median(decode_ms)) if decode_ms else None},
            **{name: run.timings.summary() for name, run in runs.items()},
        },
        "speedup_vs_cpu_threads": _speedup(runs["cpu_threads"], runs["gpu"]),
        "verdict": {"passed": passed, "failures": failures, "notes": notes},
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    suffix = "__video" if video is not None else ""
    out = RESULTS / f"parity__{model_id}__{device}{suffix}.json"
    out.write_text(json.dumps(result, indent=2, allow_nan=True), encoding="utf-8")
    return out, passed


def _speedup(cpu: Run, gpu: Run) -> float | None:
    a, b = np.array(cpu.timings.total), np.array(gpu.timings.total)
    return float(np.median(a) / np.median(b)) if a.size and b.size else None


def _describe_input(images: Path, video: Path | None, frames: int) -> dict[str, Any]:
    if video is not None:  # never the file name: it may say who the rider is
        return {"kind": "video", "sha256": sha256(video), "frames": frames}
    try:
        where = images.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        where = "outside the repository"
    return {"kind": "images", "folder": where, "frames": frames}


def _compare_video_analyses(cpu: list[Any], gpu: list[Any], video: Path) -> AnalysisComparison:
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    profile = ProfileCatalog().get("road-endurance")

    def result(poses: list[Any]) -> Any:
        kept = [(i / fps, p) for i, p in enumerate(poses) if p is not None]
        track = Track.from_poses([t for t, _ in kept], [p for _, p in kept])
        return analyze(track, profile, height)

    return compare_analyses(result(cpu), result(gpu))


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(
        prog="obf-bench parity", description="GPU vs CPU parity of the reference analysis (#47)"
    )
    parser.add_argument("--device", choices=["dml", "cuda"], default="dml")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--images", type=Path, default=ZENODO_IMAGES)
    parser.add_argument("--video", type=Path, default=None, help="your own video (stays local)")
    parser.add_argument("--max-frames", type=int, default=None)
    parser.add_argument(
        "--threads",
        type=int,
        default=reference_cpu_threads(os.cpu_count(), CPU_THREADS),
        help="CPU threads of the reference analysis (default: the engine's choice)",
    )
    parser.add_argument("--models-dir", type=Path, default=MODELS)
    args = parser.parse_args(argv)
    out, passed = run_parity(
        args.device,
        args.model,
        args.images,
        args.video,
        args.max_frames,
        args.threads,
        args.models_dir,
    )
    print(f"Résultat : {out}")
    if passed:
        print("ÉQUIVALENT : l'écart GPU/CPU reste sous les seuils.")
    else:
        print("ÉCART TROP GRAND : voir « verdict » dans le fichier de résultat.")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
