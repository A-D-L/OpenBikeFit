"""Regenerate the desktop UI test fixtures from the real engine in simulated mode.

Usage: ``just ui-fixtures`` (or ``uv run python scripts/make_ui_fixtures.py``).
"""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient
from openbikefit import simulation
from openbikefit.adapters.api.app import create_app
from openbikefit.adapters.capture.sources import render_rider
from openbikefit.bootstrap import Config, build_services

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "apps" / "desktop" / "src" / "test" / "fixtures"
FPS = 30.0
SECONDS = 10.0
SIZE = (1600, 1200)  # the simulated processor's pixel space
KEEP_VALUES = 5  # keep fixtures small


def main() -> None:
    tmp = Path(tempfile.mkdtemp())
    video = tmp / "rider.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter.fourcc(*"MJPG"), FPS, SIZE)
    for i in range(int(FPS * SECONDS)):
        writer.write(render_rider(i / FPS, *SIZE, simulation.RiderGeometry(), simulation.Motion()))
    writer.release()

    config = Config(
        data_dir=tmp / "data",
        models_dir=tmp / "models",
        manifest=ROOT / "models" / "manifest.json",
        simulated=True,
    )
    auth = {"Authorization": "Bearer fixtures"}
    app = create_app(build_services(config, "fixtures"))
    with TestClient(app, base_url="http://127.0.0.1") as client:

        def analyse(**extra: object) -> dict[str, object]:
            body = {"video_path": str(video), "mm_per_px": 0.5, **extra}
            job = client.post("/analyses", headers=auth, json=body).json()
            while True:
                job = client.get(f"/jobs/{job['id']}", headers=auth).json()
                if job["status"] in ("done", "failed"):
                    break
                time.sleep(0.1)
            if job["status"] != "done":
                raise SystemExit(f"analysis failed: {job['error']}")
            return job

        bike = client.post("/bikes", headers=auth, json={"name": "Route"}).json()
        position = bike["positions"][0]["id"]
        for height in (720, 726):
            client.post(
                f"/positions/{position}/revisions",
                headers=auth,
                json={"settings": {"saddle_height": height, "crank_length": 172.5}},
            )
            job = analyse(position_id=position)
        detail = client.get(f"/sessions/{job['session_id']}", headers=auth).json()
        profiles = client.get("/profiles", headers=auth).json()
        bikes = client.get("/bikes", headers=auth).json()
        history = client.get(f"/positions/{position}/history", headers=auth).json()
        settings = client.get("/bike-settings", headers=auth).json()
        sessions = client.get("/sessions", headers=auth).json()
        capture_id = detail["captures"][0]["id"]
        angles = client.get(f"/captures/{capture_id}/angles", headers=auth).json()

    analyses = [c["analysis"] for c in detail["captures"]]
    analyses += [s["analysis"] for e in history["entries"] for s in e["sessions"]]
    for analysis in analyses:
        analysis["bdc_indices"] = analysis["bdc_indices"][:KEEP_VALUES]
        for metric in analysis["metrics"].values():
            metric["values"] = metric["values"][:KEEP_VALUES]
    # Three seconds of angles are enough to draw the chart in tests.
    keep = int(np.searchsorted(angles["ts"], angles["ts"][0] + 3.0))
    for key in ("ts", "knee_flexion", "hip_angle", "back_angle"):
        angles[key] = [None if v is None else round(v, 2) for v in angles[key][:keep]]
    angles["bdc_indices"] = [i for i in angles["bdc_indices"] if i < keep]
    OUT.mkdir(parents=True, exist_ok=True)
    files = {
        "session.json": detail,
        "profiles.json": profiles,
        "bikes.json": bikes,
        "history.json": history,
        "bike-settings.json": settings,
        "sessions.json": sessions,
        "angles.json": angles,
    }
    for name, data in files.items():
        (OUT / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(OUT / name)


if __name__ == "__main__":
    main()
