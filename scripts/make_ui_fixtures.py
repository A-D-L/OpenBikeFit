"""Regenerate the desktop UI test fixtures from the real engine in simulated mode.

Usage: ``just ui-fixtures`` (or ``uv run python scripts/make_ui_fixtures.py``).
"""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import cv2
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
        body = {"video_path": str(video), "mm_per_px": 0.5}
        job = client.post("/analyses", headers=auth, json=body).json()
        while True:
            job = client.get(f"/jobs/{job['id']}", headers=auth).json()
            if job["status"] in ("done", "failed"):
                break
            time.sleep(0.1)
        if job["status"] != "done":
            raise SystemExit(f"analysis failed: {job['error']}")
        detail = client.get(f"/sessions/{job['session_id']}", headers=auth).json()
        profiles = client.get("/profiles", headers=auth).json()

    for capture in detail["captures"]:
        analysis = capture["analysis"]
        analysis["bdc_indices"] = analysis["bdc_indices"][:KEEP_VALUES]
        for metric in analysis["metrics"].values():
            metric["values"] = metric["values"][:KEEP_VALUES]
    OUT.mkdir(parents=True, exist_ok=True)
    for name, data in (("session.json", detail), ("profiles.json", profiles)):
        (OUT / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(OUT / name)


if __name__ == "__main__":
    main()
