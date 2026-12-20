"""Spike S7 command line: run pose models on videos, store tracks, compute stability metrics.

Usage:
    obf-bench run --video bench/data/videos/x.mp4 --model rtmpose-m-halpe26 [--device cpu]
    obf-bench summary
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from openbikefit_bench.keypoints import NUM_KEYPOINTS
from openbikefit_bench.metrics import Track, stability_report
from openbikefit_bench.models import RTMO, MediaPipePose, PoseModel, RTMPose, YoloxDetector
from openbikefit_bench.runtime import Device, fingerprint, lower_priority
from openbikefit_bench.video import PERTURBATIONS, read_frames

log = logging.getLogger("obf-bench")

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = ROOT / "models" / "manifest.json"
WEIGHTS = ROOT / "bench" / "data" / "models"
RESULTS = ROOT / "bench" / "results"
TRACKS = ROOT / "bench" / "data" / "tracks"
WARMUP_FRAMES = 20


def load_manifest() -> dict[str, dict[str, Any]]:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return {m["id"]: m for m in data["models"]}


def build_model(model_id: str, device: Device, video: bool = True) -> PoseModel:
    manifest = load_manifest()
    spec = manifest[model_id]
    path = str(WEIGHTS / spec["file"])
    match spec["runtime"]:
        case "rtmpose":
            det_spec = manifest[spec["detector"]]
            detector = YoloxDetector(str(WEIGHTS / det_spec["file"]), device)
            size = tuple(spec.get("input_size", [192, 256]))
            return RTMPose(
                model_id,
                spec["schema"],
                path,
                detector,
                device,
                (size[0], size[1]),
                detect_every=15 if video else 1,
            )
        case "rtmo":
            return RTMO(model_id, path, device, spec["schema"])
        case "mediapipe":
            if device != "cpu":
                raise ValueError("MediaPipe runs on CPU only in this benchmark")
            return MediaPipePose(model_id, path, video=video)
        case other:
            raise ValueError(f"unknown runtime {other}")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(
    video: Path, model_id: str, device: Device, perturbation: str, max_seconds: float | None
) -> Path:
    lower_priority()
    model = build_model(model_id, device)
    perturb = PERTURBATIONS[perturbation]
    ts: list[float] = []
    xy: list[np.ndarray] = []
    conf: list[np.ndarray] = []
    latencies: list[float] = []
    for frame in read_frames(str(video), max_seconds):
        image = perturb(frame.image)
        start = time.perf_counter()
        pose = model(image)
        latencies.append(time.perf_counter() - start)
        ts.append(frame.ts)
        xy.append(pose.xy)
        conf.append(pose.conf)
    if len(ts) <= WARMUP_FRAMES:
        raise ValueError("video too short")

    track = Track(
        ts=np.array(ts), xy=np.array(xy).reshape(-1, NUM_KEYPOINTS, 2), conf=np.array(conf)
    )
    report = stability_report(track)
    lat = np.array(latencies[WARMUP_FRAMES:]) * 1000.0
    stem = f"{video.stem}__{model_id}__{device}__{perturbation}"
    TRACKS.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(TRACKS / f"{stem}.npz", ts=track.ts, xy=track.xy, conf=track.conf)

    result = {
        "spike": "S7",
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "video": {"name": video.name, "sha256": sha256(video), "frames": len(ts)},
        "model": model_id,
        "perturbation": perturbation,
        "hardware": fingerprint(device),
        "latency_ms": {
            "median": float(np.median(lat)),
            "p95": float(np.percentile(lat, 95)),
            "fps_sustained": float(1000.0 / lat.mean()),
            "includes": "pre- and post-processing, detector when it runs",
        },
        "stability": dataclasses.asdict(report),
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"{stem}.json"
    out.write_text(json.dumps(result, indent=2, allow_nan=True), encoding="utf-8")
    log.info("wrote %s", out)
    return out


def summary() -> None:
    rows = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(RESULTS.glob("*.json"))]
    header = f"{'video':28} {'model':22} {'dev':4} {'pert':8} {'fps':>6} {'BDC':>6} {'±':>5} {'jit':>5} {'jump%':>6}"
    print(header)
    for r in rows:
        s = r["stability"]
        print(
            f"{r['video']['name'][:28]:28} {r['model'][:22]:22} {r['hardware']['device']:4} "
            f"{r['perturbation']:8} {r['latency_ms']['fps_sustained']:6.1f} {s['knee_bdc_deg']:6.1f} "
            f"{s['knee_bdc_sd_deg']:5.1f} {s['knee_jitter_deg']:5.2f} {100 * s['jump_rate']:6.2f}"
        )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="obf-bench")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run")
    p_run.add_argument("--video", type=Path, required=True)
    p_run.add_argument("--model", required=True)
    p_run.add_argument("--device", choices=["cpu", "dml", "cuda"], default="cpu")
    p_run.add_argument("--perturbation", choices=sorted(PERTURBATIONS), default="original")
    p_run.add_argument("--max-seconds", type=float, default=None)
    sub.add_parser("summary")
    args = parser.parse_args()
    if args.cmd == "run":
        run(args.video, args.model, args.device, args.perturbation, args.max_seconds)
    else:
        summary()


if __name__ == "__main__":
    main()
