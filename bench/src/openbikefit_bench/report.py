"""Aggregate the Zenodo results into tables (markdown + JSON summary)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from openbikefit_bench.cli import RESULTS
from openbikefit_bench.zenodo import FRAMES_PER_REV, PCK_THRESHOLD, load_ground_truth

PARTS = ("shoulder", "elbow", "wrist", "hip", "knee", "ankle", "toe")
ANGLE_NAMES = ("knee", "hip", "back", "elbow", "ankle")
MODEL_ORDER = (
    "rtmpose-m-halpe26",
    "rtmpose-x-halpe26",
    "rtmo-m",
    "mediapipe-full",
    "mediapipe-heavy",
)


def values(rows: list[dict[str, Any]], key: str) -> np.ndarray:
    return np.array([r[key] for r in rows if r.get(key) is not None], dtype=np.float64)


def stats(x: np.ndarray) -> dict[str, float]:
    if x.size == 0:
        return {"n": 0}
    a = np.abs(x)
    return {
        "n": int(x.size),
        "mae": float(a.mean()),
        "median": float(np.median(a)),
        "p90": float(np.percentile(a, 90)),
        "bias": float(x.mean()),
        "mae_debiased": float(
            np.abs(x - x.mean()).mean()
        ),  # error once the constant offset is removed
    }


def phase_excess(rows: list[dict[str, Any]], name: str) -> dict[str, float]:
    """|pred(i) - pred(i+12)| minus |gt(i) - gt(i+12)|: extra variation from the model."""
    by_video: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_video.setdefault(r["video"], []).append(r)
    pred_d: list[float] = []
    gt_d: list[float] = []
    for frames in by_video.values():
        frames = sorted(frames, key=lambda r: r["frame"])
        for a, b in zip(frames[:FRAMES_PER_REV], frames[FRAMES_PER_REV:], strict=False):
            pa, pb, ga, gb = a[f"pred_{name}"], b[f"pred_{name}"], a[f"gt_{name}"], b[f"gt_{name}"]
            if None in (pa, pb, ga, gb):
                continue
            pred_d.append(abs(pa - pb))
            gt_d.append(abs(ga - gb))
    if not pred_d:
        return {"n": 0}
    return {
        "n": len(pred_d),
        "pred_mean": float(np.mean(pred_d)),
        "gt_mean": float(np.mean(gt_d)),
        "excess": float(np.mean(pred_d) - np.mean(gt_d)),
    }


def bdc_error(rows: list[dict[str, Any]]) -> dict[str, float]:
    """Knee error on the frame closest to bottom dead centre (max GT extension), per revolution."""
    by_video: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_video.setdefault(r["video"], []).append(r)
    errs: list[float] = []
    for frames in by_video.values():
        frames = sorted(frames, key=lambda r: r["frame"])
        for rev in (frames[:FRAMES_PER_REV], frames[FRAMES_PER_REV:]):
            valid = [r for r in rev if r["gt_knee"] is not None]
            if not valid:
                continue
            best = max(valid, key=lambda r: r["gt_knee"])
            if best["aerr_knee"] is not None:
                errs.append(best["aerr_knee"])
    return stats(np.array(errs))


def keyframe_split(
    rows: list[dict[str, Any]], kf: dict[tuple[str, int], np.ndarray]
) -> dict[str, float]:
    """Knee point error on hand-placed vs interpolated ground truth (bias check)."""
    from openbikefit_bench.zenodo import SIDE_KPS

    hand: list[float] = []
    interp: list[float] = []
    for r in rows:
        if r["err_knee"] is None:
            continue
        is_kf = bool(kf[(r["video"], r["frame"])][SIDE_KPS[r["side"]]["knee"]])
        (hand if is_kf else interp).append(r["err_knee"])
    return {
        "hand_median": float(np.median(hand)) if hand else float("nan"),
        "interp_median": float(np.median(interp)) if interp else float("nan"),
        "hand_n": len(hand),
        "interp_n": len(interp),
    }


def summarise(path: Path, kf: dict[tuple[str, int], np.ndarray]) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data["rows"]
    pck = {}
    med_err = {}
    for part in PARTS:
        errs = values(rows, f"err_{part}")
        attempted = sum(1 for r in rows if f"err_{part}" in r)
        pck[part] = float(np.sum(errs <= PCK_THRESHOLD) / max(attempted, 1)) if errs.size else None
        med_err[part] = float(np.median(errs)) if errs.size else None
    all_errs = np.concatenate(
        [values(rows, f"err_{p}") for p in PARTS if values(rows, f"err_{p}").size]
    )
    missing_knee = float(np.mean([r["pred_knee"] is None for r in rows]))
    sd = values(rows, "knee_perturb_sd")
    per_video = {}
    for video in sorted({r["video"] for r in rows}):
        vr = [r for r in rows if r["video"] == video]
        per_video[video] = stats(values(vr, "aerr_knee")).get("mae")
    return {
        "model": data["model"],
        "images": len(rows),
        "pck": pck,
        "pck_all": float(np.mean(all_errs <= PCK_THRESHOLD)),
        "median_err_thigh": med_err,
        "angles": {n: stats(values(rows, f"aerr_{n}")) for n in ANGLE_NAMES},
        "knee_bdc": bdc_error(rows),
        "phase": {n: phase_excess(rows, n) for n in ("knee", "hip", "back")},
        "perturb_knee_sd": {
            "median": float(np.median(sd)),
            "p90": float(np.percentile(sd, 90)),
            "n": int(sd.size),
        }
        if sd.size
        else None,
        "missing_knee_rate": missing_knee,
        "keyframe_split": keyframe_split(rows, kf),
        "per_video_knee_mae": per_video,
        "latency_ms_cpu_with_detector": data.get("latency_ms"),
    }


def fmt(v: float | None, nd: int = 1) -> str:
    return "–" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{v:.{nd}f}"


def markdown(summaries: list[dict[str, Any]], speed: dict[str, dict[str, Any]]) -> str:
    lines = [
        "### Justesse (480 images, côté filmé, points visibles)",
        "",
        "| Modèle | PCK@0,1 cuisse | Genou | Genou, biais retiré | Genou au PMB | Hanche | Dos | Coude | Cheville |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s in summaries:
        a = s["angles"]
        lines.append(
            f"| {s['model']} | {100 * s['pck_all']:.0f} % | {fmt(a['knee'].get('mae'))}° | "
            f"{fmt(a['knee'].get('mae_debiased'))}° | "
            f"{fmt(s['knee_bdc'].get('mae'))}° (biais {fmt(s['knee_bdc'].get('bias'))}°) | "
            f"{fmt(a['hip'].get('mae'))}° | {fmt(a['back'].get('mae'))}° | {fmt(a['elbow'].get('mae'))}° | "
            f"{fmt(a['ankle'].get('mae'))}° |"
        )
    lines += [
        "",
        "Erreur absolue moyenne d'angle. PMB = point mort bas (image la plus proche).",
        "",
        "### Stabilité",
        "",
        "| Modèle | Écart-type du genou sous perturbation (médiane / 90ᵉ c.) | Variation en trop d'un tour à l'autre : genou / hanche / dos | Genou non trouvé |",
        "| --- | --- | --- | --- |",
    ]
    for s in summaries:
        p = s["perturb_knee_sd"] or {}
        ph = s["phase"]
        lines.append(
            f"| {s['model']} | {fmt(p.get('median'))}° / {fmt(p.get('p90'))}° | "
            f"{fmt(ph['knee'].get('excess'))}° / {fmt(ph['hip'].get('excess'))}° / {fmt(ph['back'].get('excess'))}° | "
            f"{100 * s['missing_knee_rate']:.1f} % |"
        )
    if speed:
        lines += [
            "",
            "### Vitesse",
            "",
            "| Modèle | CPU 2 threads, pose seule | CPU, avec détecteur | GPU DirectML, pose seule |",
            "| --- | --- | --- | --- |",
        ]
        for model in MODEL_ORDER:
            sp = speed.get(model, {})

            def f(key: str, sp: dict[str, Any] = sp) -> str:
                v = sp.get(key)
                return f"{v['median']:.0f} ms ({v['fps']:.0f} img/s)" if v else "–"

            lines.append(f"| {model} | {f('cpu_pose')} | {f('cpu_full')} | {f('dml_pose')} |")
    return "\n".join(lines)


def load_speed() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for p in RESULTS.glob("speed__*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        dev = d["hardware"]["device"]
        entry = out.setdefault(d["model"], {})
        entry[f"{dev}_pose"] = d.get("latency_pose_only_ms")
        entry[f"{dev}_full"] = d.get("latency_ms")
    return out


def main() -> None:
    gts = load_ground_truth()
    kf = {(g.video, g.frame): g.keyframe & g.manual for g in gts}
    files = {p.name.split("__")[1]: p for p in RESULTS.glob("zenodo__*__cpu__perturb.json")}
    summaries = [summarise(files[m], kf) for m in MODEL_ORDER if m in files]
    speed = load_speed()
    (RESULTS / "summary.json").write_text(
        json.dumps({"zenodo": summaries, "speed": speed}, indent=2), encoding="utf-8"
    )
    text = markdown(summaries, speed)
    (RESULTS / "summary.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
