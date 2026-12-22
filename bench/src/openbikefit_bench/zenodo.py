"""Accuracy and stability on the Zenodo cycling pose dataset (Vella & Guillaumier, CC BY 4.0).

The CVAT export is in interpolation mode: points with keyframe="1" were placed by hand, the
others were interpolated and then reviewed frame by frame (dataset README). Ground truth = all
visible (non-occluded) points; whether each was a keyframe is kept to check for a bias.
Each video has 24 frames evenly spaced over two pedal revolutions, so frame i and i + 12
are at (about) the same crank angle: their difference measures repeatability.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from openbikefit_bench.cli import RESULTS, build_model
from openbikefit_bench.keypoints import Kp, Pose
from openbikefit_bench.metrics import incline_to_horizontal, joint_angle
from openbikefit_bench.runtime import Device, fingerprint, lower_priority
from openbikefit_bench.video import Image, darken, jpeg

log = logging.getLogger("obf-zenodo")

ROOT = Path(__file__).resolve().parents[3]
DATASET = ROOT / "bench" / "data" / "zenodo-cycling-pose"
FRAMES_PER_REV = 12
PCK_THRESHOLD = 0.1  # fraction of the thigh length
SHIFT_FRACTION = 0.03
SCALE_FACTOR = 0.85
WARMUP_IMAGES = 5

LABEL_TO_KP: dict[str, Kp] = {
    "left_shoulder": Kp.L_SHOULDER,
    "right_shoulder": Kp.R_SHOULDER,
    "left_elbow": Kp.L_ELBOW,
    "right_elbow": Kp.R_ELBOW,
    "left_wrist": Kp.L_WRIST,
    "right_wrist": Kp.R_WRIST,
    "left_hip": Kp.L_HIP,
    "right_hip": Kp.R_HIP,
    "left_knee": Kp.L_KNEE,
    "right_knee": Kp.R_KNEE,
    "left_ankle": Kp.L_ANKLE,
    "right_ankle": Kp.R_ANKLE,
    "left_foot_index": Kp.L_TOE,
    "right_foot_index": Kp.R_TOE,
}
SIDE_KPS: dict[str, dict[str, Kp]] = {
    "left": {
        "shoulder": Kp.L_SHOULDER,
        "elbow": Kp.L_ELBOW,
        "wrist": Kp.L_WRIST,
        "hip": Kp.L_HIP,
        "knee": Kp.L_KNEE,
        "ankle": Kp.L_ANKLE,
        "toe": Kp.L_TOE,
    },
    "right": {
        "shoulder": Kp.R_SHOULDER,
        "elbow": Kp.R_ELBOW,
        "wrist": Kp.R_WRIST,
        "hip": Kp.R_HIP,
        "knee": Kp.R_KNEE,
        "ankle": Kp.R_ANKLE,
        "toe": Kp.R_TOE,
    },
}
ANGLES: dict[str, tuple[str, str, str]] = {
    "knee": ("hip", "knee", "ankle"),
    "hip": ("shoulder", "hip", "knee"),
    "elbow": ("shoulder", "elbow", "wrist"),
    "ankle": ("knee", "ankle", "toe"),
}


@dataclass
class GtFrame:
    video: str
    frame: int
    image_path: Path
    xy: NDArray[np.float64] = field(default_factory=lambda: np.full((19, 2), np.nan))
    manual: NDArray[np.bool_] = field(
        default_factory=lambda: np.zeros(19, bool)
    )  # visible, reviewed
    keyframe: NDArray[np.bool_] = field(
        default_factory=lambda: np.zeros(19, bool)
    )  # placed by hand
    occluded: NDArray[np.bool_] = field(default_factory=lambda: np.zeros(19, bool))


def image_path(images_root: Path, frame: int) -> Path:
    """The export numbers frames globally (0-479), matching frame_{n:06d}.PNG.

    The dataset README says frame indices restart per task; the XML says otherwise, and the
    global numbering is the one that matches the image files.
    """
    return images_root / "default" / f"frame_{frame:06d}.PNG"


def load_ground_truth(dataset: Path = DATASET) -> list[GtFrame]:
    root = ET.parse(dataset / "annotations.xml").getroot()
    task_list = list(root.iter("task"))
    tasks = {t.findtext("id"): t.findtext("name") or "" for t in task_list}
    images_root = dataset / "images"
    frames: dict[tuple[str, int], GtFrame] = {}
    for track in root.iter("track"):
        if track.get("label") != "person":
            continue
        task_id = track.get("task_id", "")
        video = tasks[task_id]
        for skel in track.iter("skeleton"):
            idx = int(skel.get("frame", "0"))
            key = (video, idx)
            if key not in frames:
                frames[key] = GtFrame(video, idx, image_path(images_root, idx))
            gt = frames[key]
            for pt in skel.iter("points"):
                kp = LABEL_TO_KP.get(pt.get("label", ""))
                if kp is None or pt.get("outside") == "1":
                    continue
                x, y = (float(v) for v in pt.get("points", "nan,nan").split(","))
                gt.xy[kp] = (x, y)
                gt.occluded[kp] = pt.get("occluded") == "1"
                gt.manual[kp] = not gt.occluded[kp]
                gt.keyframe[kp] = pt.get("keyframe") == "1"
    return sorted(frames.values(), key=lambda f: (f.video, f.frame))


def near_side(frames: list[GtFrame]) -> str:
    left = sum(int(f.occluded[list(SIDE_KPS["left"].values())].sum()) for f in frames)
    right = sum(int(f.occluded[list(SIDE_KPS["right"].values())].sum()) for f in frames)
    return "left" if left <= right else "right"


def angles_of(xy: NDArray[np.float64], side: str) -> dict[str, float]:
    k = SIDE_KPS[side]
    out = {
        name: float(joint_angle(xy[k[a]], xy[k[b]], xy[k[c]])) for name, (a, b, c) in ANGLES.items()
    }
    out["back"] = float(incline_to_horizontal(xy[k["hip"]], xy[k["shoulder"]]))
    return out


def gt_angle_valid(gt: GtFrame, side: str, name: str) -> bool:
    k = SIDE_KPS[side]
    parts = ("hip", "shoulder") if name == "back" else ANGLES[name]
    return all(gt.manual[k[p]] for p in parts)


# --- perturbations for the sensitivity test --------------------------------------------------


def shift(image: Image) -> tuple[Image, Callable[[NDArray[np.float64]], NDArray[np.float64]]]:
    dx = round(image.shape[1] * SHIFT_FRACTION)
    m = np.float32([[1, 0, dx], [0, 1, dx]])
    out = cv2.warpAffine(
        image, m, (image.shape[1], image.shape[0]), borderMode=cv2.BORDER_REPLICATE
    )
    return out, lambda xy: xy - dx


def scale(image: Image) -> tuple[Image, Callable[[NDArray[np.float64]], NDArray[np.float64]]]:
    out = cv2.resize(image, None, fx=SCALE_FACTOR, fy=SCALE_FACTOR, interpolation=cv2.INTER_AREA)
    return out, lambda xy: xy / SCALE_FACTOR


def photometric(
    fn: Callable[[Image], Image],
) -> Callable[[Image], tuple[Image, Callable[[NDArray[np.float64]], NDArray[np.float64]]]]:
    return lambda image: (fn(image), lambda xy: xy)


PERTURB = {
    "shift3": shift,
    "scale85": scale,
    "jpeg40": photometric(jpeg(40)),
    "dark40": photometric(darken(0.6)),
}


# --- evaluation ------------------------------------------------------------------------------


def evaluate(
    model_id: str, device: Device, perturb: bool, limit: int | None, speed: bool = False
) -> Path:
    lower_priority()
    gts = load_ground_truth()
    if limit:
        gts = gts[:limit]
    by_video: dict[str, list[GtFrame]] = {}
    for g in gts:
        by_video.setdefault(g.video, []).append(g)
    sides = {v: near_side(fs) for v, fs in by_video.items()}

    model = build_model(model_id, device, video=False)
    rows: list[dict[str, Any]] = []
    latencies: list[float] = []
    pose_only: list[float] = []
    for n, gt in enumerate(gts):
        image = cv2.imread(str(gt.image_path))
        if image is None:
            raise OSError(f"cannot read {gt.image_path}")
        start = time.perf_counter()
        pose: Pose = model(image)
        if n >= WARMUP_IMAGES:
            elapsed = time.perf_counter() - start
            latencies.append(elapsed)
            pose_only.append(elapsed - float(getattr(model, "last_detect_s", 0.0)))
        side = sides[gt.video]
        k = SIDE_KPS[side]
        thigh = float(np.linalg.norm(gt.xy[k["hip"]] - gt.xy[k["knee"]]))
        row: dict[str, Any] = {
            "video": gt.video,
            "frame": gt.frame,
            "side": side,
            "thigh_px": thigh,
        }
        for part, kp in k.items():
            ok = gt.manual[kp] and not np.isnan(pose.xy[kp]).any()
            row[f"err_{part}"] = (
                float(np.linalg.norm(pose.xy[kp] - gt.xy[kp]) / thigh) if ok else None
            )
            row[f"conf_{part}"] = float(pose.conf[kp])
        pred_angles = angles_of(pose.xy, side)
        gt_angles = angles_of(gt.xy, side)
        for name in (*ANGLES, "back"):
            valid = gt_angle_valid(gt, side, name) and np.isfinite(pred_angles[name])
            row[f"pred_{name}"] = pred_angles[name] if np.isfinite(pred_angles[name]) else None
            row[f"gt_{name}"] = gt_angles[name] if gt_angle_valid(gt, side, name) else None
            row[f"aerr_{name}"] = pred_angles[name] - gt_angles[name] if valid else None
        if perturb:
            knees = [pred_angles["knee"]]
            for pname, fn in PERTURB.items():
                img2, back = fn(image)
                p2 = model(img2)
                knee2 = angles_of(back(p2.xy), side)["knee"]
                row[f"knee_{pname}"] = knee2 if np.isfinite(knee2) else None
                knees.append(knee2)
            finite = [v for v in knees if np.isfinite(v)]
            row["knee_perturb_sd"] = float(np.std(finite)) if len(finite) >= 3 else None
        rows.append(row)
        if n % 50 == 0:
            log.info("%s %s: %d/%d", model_id, device, n, len(gts))

    lat = np.array(latencies) * 1000.0
    po = np.array(pose_only) * 1000.0
    result = {
        "spike": "S7",
        "dataset": "zenodo-cycling-pose (10.5281/zenodo.20800829)",
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": model_id,
        "hardware": fingerprint(device),
        "mode": "independent images (detector on every image)",
        "latency_ms": {
            "median": float(np.median(lat)),
            "p95": float(np.percentile(lat, 95)),
            "fps": float(1000.0 / lat.mean()),
        }
        if lat.size
        else None,
        "latency_pose_only_ms": {
            "median": float(np.median(po)),
            "p95": float(np.percentile(po, 95)),
            "fps": float(1000.0 / po.mean()),
        }
        if po.size
        else None,
        "rows": rows,
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    prefix = "speed" if speed else "zenodo"
    out = RESULTS / f"{prefix}__{model_id}__{device}{'__perturb' if perturb else ''}.json"
    out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    log.info("wrote %s", out)
    return out


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="obf-zenodo")
    parser.add_argument("--model", required=True)
    parser.add_argument("--device", choices=["cpu", "dml", "cuda"], default="cpu")
    parser.add_argument("--perturb", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--speed", action="store_true", help="timing run: write speed__*.json")
    args = parser.parse_args()
    evaluate(args.model, args.device, args.perturb, args.limit, args.speed)


if __name__ == "__main__":
    main()
