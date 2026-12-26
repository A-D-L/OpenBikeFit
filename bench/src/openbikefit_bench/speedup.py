"""Where the analysis spends its time, and what cheaper ways to do it cost in accuracy (#64).

The engine runs the rider detector (YOLOX-m) on every frame of the analysis. This compares it,
on the public Zenodo clips, with cheaper ways to give the pose model its crop, and measures the
playback encoder. Accuracy does not depend on the machine; the timings are those of this one.

- ``every``: the detector on every frame (the engine's analysis), the baseline;
- ``track15``: the detector every 15 frames, the box follows the pose in between (live mode);
- ``median4``, ``median8``, ``union8``: the detector on 4 or 8 frames spread over the clip, one
  crop for the whole clip (the median box, or the box around them all);
- ``interp8``: 8 detections, the box interpolated in between.

The clips have 24 frames over two crank turns: frames are further apart than in a real video,
which is the hard case for ``track15``.

Usage: python -m openbikefit_bench.speedup --out speedup.json
"""

from __future__ import annotations

import argparse
import json
import logging
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray
from openbikefit.adapters.inference.factory import build_processor
from openbikefit.adapters.inference.onnx import ORT_ERRORS, RTMPoseProcessor
from openbikefit.adapters.inference.registry import ModelRegistry
from openbikefit.application.ports import Frame

from openbikefit_bench.runtime import ensure_gpu_free, fingerprint, lower_priority
from openbikefit_bench.zenodo import (
    ANGLES,
    DATASET,
    FRAMES_PER_REV,
    GtFrame,
    angles_of,
    gt_angle_valid,
    load_ground_truth,
    near_side,
)

log = logging.getLogger("obf-bench.speedup")
ROOT = Path(__file__).resolve().parents[3]
NAMES = (*ANGLES, "back")
MODEL = "rtmpose-m-halpe26"
NEVER = 10**9  # detect_every: only frame 0 would detect, and it is never given
WARMUP = 5
BATCHES = (1, 4, 8, 16)
PLAYBACK_FRAMES = 300
PLAYBACK_SIZE = (540, 960)
# None: OpenCV's writer, as the engine does. Its OPENCV_FFMPEG_WRITER_OPTIONS had no effect.
ENCODERS: dict[str, dict[str, str] | None] = {
    "opencv": None,
    "good_cpu4": {"deadline": "good", "cpu-used": "4", "threads": "4"},
    "realtime_cpu4": {"deadline": "realtime", "cpu-used": "4", "threads": "4"},
    "realtime_cpu8": {"deadline": "realtime", "cpu-used": "8", "threads": "4"},
    "realtime_cpu8_1t": {"deadline": "realtime", "cpu-used": "8", "threads": "1"},
}
PLAYBACK_BITRATE = 4_000_000


def processor(threads: int, detect_every: int, device: str) -> RTMPoseProcessor:
    registry = ModelRegistry(ROOT / "models" / "manifest.json", ROOT / "bench" / "data" / "models")
    preferred = {"cpu": ("CPUExecutionProvider",), "dml": ("DmlExecutionProvider",)}[device]
    built = build_processor(
        registry, MODEL, preferred, detect_every=detect_every, cpu_threads=threads
    )
    assert isinstance(built, RTMPoseProcessor)
    return built


Boxes = NDArray[np.float64]
Plan = Callable[[NDArray[np.int64], Boxes, int], Boxes]  # keyframes, their boxes, n → n boxes


def median_box(at: NDArray[np.int64], boxes: Boxes, n: int) -> Boxes:
    return np.repeat(np.median(boxes, axis=0)[None], n, axis=0)


def union_box(at: NDArray[np.int64], boxes: Boxes, n: int) -> Boxes:
    box = np.concatenate([boxes[:, :2].min(axis=0), boxes[:, 2:].max(axis=0)])
    return np.repeat(box[None], n, axis=0)


def interpolated(at: NDArray[np.int64], boxes: Boxes, n: int) -> Boxes:
    return np.stack([np.interp(np.arange(n), at, boxes[:, k]) for k in range(4)], axis=1)


class Planned:
    """The detector on a few frames only; ``plan`` gives every frame its box from those."""

    def __init__(self, inner: RTMPoseProcessor, keyframes: int, plan: Plan) -> None:
        self.inner, self.keyframes, self.plan = inner, keyframes, plan
        self.detections = 0

    def prepare(self, images: list[NDArray[np.uint8]]) -> None:
        found = []
        for i in np.linspace(0, len(images) - 1, self.keyframes).round().astype(int):
            self.detections += 1
            box = self.inner.detector(images[i])
            if box is not None:
                found.append((i, box))
        at = np.array([i for i, _ in found])
        self.boxes = self.plan(at, np.array([b for _, b in found]), len(images))

    def process(self, frame: Frame) -> Any:
        self.inner.detect_every = NEVER
        self.inner._box, self.inner._frames = self.boxes[frame.frame_id], 1
        return self.inner.process(frame)


def run(clips: dict[str, list[GtFrame]], proc: Any) -> tuple[dict[str, list[Any]], list[float]]:
    poses: dict[str, list[Any]] = {}
    ms: list[float] = []
    for name, gts in clips.items():
        images = [cv2.imread(str(g.image_path)) for g in gts]
        start = time.perf_counter()
        if isinstance(proc, Planned):
            proc.prepare(images)
        else:
            proc.reset()
        poses[name] = [
            proc.process(Frame(im, i / 30.0, 0.0, name, i)) for i, im in enumerate(images)
        ]
        ms.append((time.perf_counter() - start) * 1000.0 / len(images))
    return poses, ms[1:]  # the first clip warms up


def score(
    clips: dict[str, list[GtFrame]], poses: dict[str, list[Any]], base: dict[str, list[Any]]
) -> dict[str, Any]:
    """Gap to the baseline, error against the annotations, repeatability turn to turn."""
    gap: dict[str, list[float]] = {n: [] for n in NAMES}
    error: dict[str, list[float]] = {n: [] for n in NAMES}
    clip_median: dict[str, list[float]] = {n: [] for n in NAMES}
    excess: dict[str, list[float]] = {n: [] for n in NAMES}
    missing = 0
    for clip, gts in clips.items():
        side = near_side(gts)
        nan = dict.fromkeys(NAMES, float("nan"))
        a = [angles_of(p.xy, side) if p is not None else nan for p in poses[clip]]
        b = [angles_of(p.xy, side) if p is not None else nan for p in base[clip]]
        g = [angles_of(gt.xy, side) for gt in gts]
        missing += sum(p is None for p in poses[clip])
        for n in NAMES:
            d = np.array([x[n] - y[n] for x, y in zip(a, b)])
            gap[n].extend(np.abs(d).tolist())
            clip_median[n].append(float(abs(np.nanmedian(d))))
            error[n].extend(
                x[n] - y[n] for x, y, gt in zip(a, g, gts) if gt_angle_valid(gt, side, n)
            )
            for i in range(len(gts) - FRAMES_PER_REV):
                j = i + FRAMES_PER_REV
                if gt_angle_valid(gts[i], side, n) and gt_angle_valid(gts[j], side, n):
                    excess[n].append((a[j][n] - a[i][n]) - (g[j][n] - g[i][n]))

    def q(v: list[float], p: float) -> float:
        return round(float(np.nanpercentile(np.abs(v), p)), 3)

    return {
        "missing": missing,
        **{
            n: {
                "gap_p50": q(gap[n], 50),
                "gap_p95": q(gap[n], 95),
                "gap_p99": q(gap[n], 99),
                "clip_median_gap_max": round(float(np.nanmax(clip_median[n])), 3),
                "error_sd": round(float(np.nanstd(error[n])), 3),
                "turn_to_turn_p50": q(excess[n], 50),
            }
            for n in NAMES
        },
    }


def batches(proc: RTMPoseProcessor) -> dict[str, float | str]:
    """Milliseconds per frame of the pose model alone, several crops at once."""
    out: dict[str, float | str] = {}
    w, h = proc.input_size
    for n in BATCHES:
        blob = np.random.default_rng(0).normal(size=(n, 3, h, w)).astype(np.float32)
        try:
            times = []
            for _ in range(WARMUP + 20):
                start = time.perf_counter()
                proc._sess.run(None, {proc._input: blob})
                times.append((time.perf_counter() - start) * 1000.0 / n)
            out[str(n)] = round(float(np.median(times[WARMUP:])), 2)
        except ORT_ERRORS as e:  # a fixed batch size: said in the result
            out[str(n)] = type(e).__name__
    return out


def write_opencv(path: Path, images: list[NDArray[np.uint8]]) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"VP80"), 30.0, PLAYBACK_SIZE)
    assert writer.isOpened()
    for i in range(PLAYBACK_FRAMES):
        writer.write(images[i % len(images)])
    writer.release()


def write_av(path: Path, images: list[NDArray[np.uint8]], options: dict[str, str]) -> None:
    import av

    with av.open(str(path), "w") as container:
        stream: Any = container.add_stream("libvpx", rate=30, options=options)
        stream.width, stream.height = PLAYBACK_SIZE
        stream.pix_fmt, stream.bit_rate = "yuv420p", PLAYBACK_BITRATE
        for i in range(PLAYBACK_FRAMES):
            frame = av.VideoFrame.from_ndarray(images[i % len(images)], format="bgr24")
            container.mux(stream.encode(frame))
        container.mux(stream.encode())


def encoders() -> dict[str, Any]:
    """Real pictures in motion: time, size and fidelity of each encoder setting."""
    images = [
        np.asarray(cv2.resize(cv2.imread(str(g.image_path)), PLAYBACK_SIZE), np.uint8)
        for g in load_ground_truth()[:24]
    ]
    out: dict[str, Any] = {}
    for name, options in ENCODERS.items():
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "copy.webm"
            start = time.perf_counter()
            if options is None:
                write_opencv(path, images)
            else:
                write_av(path, images, options)
            ms = (time.perf_counter() - start) * 1000.0 / PLAYBACK_FRAMES
            cap = cv2.VideoCapture(str(path))
            psnr = [cv2.PSNR(cap.read()[1], images[i % len(images)]) for i in range(100)]
            cap.release()
            out[name] = {
                "ms_per_frame": round(ms, 2),
                "mb_per_30s": round(path.stat().st_size / PLAYBACK_FRAMES * 900 / 1e6, 1),
                "psnr_db": round(float(np.median(psnr)), 1),
            }
        log.info("encoder %s: %s", name, out[name])
    return out


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="obf-speedup")
    parser.add_argument("--device", choices=["cpu", "dml"], default="cpu")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    lower_priority()
    if args.device != "cpu":
        ensure_gpu_free()
    clips: dict[str, list[GtFrame]] = {}
    for gt in load_ground_truth(DATASET):
        clips.setdefault(gt.video, []).append(gt)

    every = processor(args.threads, 1, args.device)
    planned = processor(args.threads, 1, args.device)
    variants: dict[str, Callable[[], Any]] = {
        "every": lambda: every,
        "track15": lambda: processor(args.threads, 15, args.device),
        "median4": lambda: Planned(planned, 4, median_box),
        "median8": lambda: Planned(planned, 8, median_box),
        "union8": lambda: Planned(planned, 8, union_box),
        "interp8": lambda: Planned(planned, 8, interpolated),
        "interp12": lambda: Planned(planned, 12, interpolated),
    }
    result: dict[str, Any] = {"hardware": fingerprint(args.device), "threads": args.threads}
    base: dict[str, list[Any]] = {}
    for name, make in variants.items():
        poses, ms = run(clips, make())
        base = base or poses
        result[name] = {"ms_per_frame": round(float(np.median(ms)), 1), **score(clips, poses, base)}
        log.info("%s: %s", name, json.dumps(result[name]))
    result["pose_batch_ms_per_frame"] = batches(every)
    log.info("batches: %s", result["pose_batch_ms_per_frame"])
    result["playback_encoder"] = encoders()
    if args.out:
        args.out.write_text(json.dumps(result, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
