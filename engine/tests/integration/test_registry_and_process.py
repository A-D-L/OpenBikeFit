from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pytest
from openbikefit.adapters.inference.providers import (
    CPU,
    CUDA,
    DIRECTML,
    OPENVINO,
    Hardware,
    recommended,
    select_providers,
)
from openbikefit.adapters.inference.registry import (
    ModelIntegrityError,
    ModelNotInstalledError,
    ModelRegistry,
    check_url,
)

pytestmark = pytest.mark.integration


class FakeResponse(io.BytesIO):
    def __init__(self, data: bytes, url: str) -> None:
        super().__init__(data)
        self._url = url

    def geturl(self) -> str:
        return self._url

    def __enter__(self) -> FakeResponse:
        return self


def make_zip(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def write_manifest(tmp_path: Path, archive: bytes, url: str, file: str) -> Path:
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "id": "m",
                        "runtime": "rtmo",
                        "schema": "coco17",
                        "file": file,
                        "url": url,
                        "sha256": hashlib.sha256(archive).hexdigest(),
                        "download_bytes": len(archive),
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return manifest


def opener_for(data: bytes, final_url: str) -> Any:
    def open_(request: urllib.request.Request) -> FakeResponse:
        del request
        return FakeResponse(data, final_url)

    return open_


def test_install_verifies_and_extracts(tmp_path: Path) -> None:
    archive = make_zip({"m/end2end.onnx": b"onnx", "m/readme.exe": b"MZ"})
    url = "https://download.openmmlab.com/m.zip"
    reg = ModelRegistry(
        write_manifest(tmp_path, archive, url, "m/m/end2end.onnx"), tmp_path / "models"
    )
    with pytest.raises(ModelNotInstalledError):
        reg.require("m")
    progress: list[int] = []
    path = reg.install("m", lambda done, _: progress.append(done), opener_for(archive, url))
    assert path.read_bytes() == b"onnx"
    assert progress[-1] == len(archive)
    assert not list((tmp_path / "models").rglob("*.exe"))  # only expected types are extracted
    assert reg.install("m", opener=opener_for(b"", url)) == path  # idempotent


def test_install_rejects_bad_hash_and_hosts(tmp_path: Path) -> None:
    archive = make_zip({"m/end2end.onnx": b"onnx"})
    url = "https://download.openmmlab.com/m.zip"
    reg = ModelRegistry(
        write_manifest(tmp_path, archive, url, "m/m/end2end.onnx"), tmp_path / "models"
    )
    with pytest.raises(ModelIntegrityError, match="sha256"):
        reg.install("m", opener=opener_for(archive + b"x", url))
    with pytest.raises(ModelIntegrityError, match="refused"):
        reg.install("m", opener=opener_for(archive, "https://evil.example/m.zip"))
    for bad in ("http://download.openmmlab.com/x", "https://example.com/x", "file:///etc/passwd"):
        with pytest.raises(ModelIntegrityError):
            check_url(bad)
    check_url("https://cdn-lfs.hf.co/x")


def test_install_rejects_path_traversal(tmp_path: Path) -> None:
    archive = make_zip({"../evil.onnx": b"x"})
    url = "https://download.openmmlab.com/m.zip"
    reg = ModelRegistry(
        write_manifest(tmp_path, archive, url, "m/end2end.onnx"), tmp_path / "models"
    )
    with pytest.raises(ModelIntegrityError, match="unsafe"):
        reg.install("m", opener=opener_for(archive, url))


@pytest.mark.parametrize(
    ("hw", "pack", "first"),
    [
        (Hardware("windows", "x64", nvidia_gpu=True), "nvidia", "TensorrtExecutionProvider"),
        (
            Hardware("linux", "x64", nvidia_gpu=True, intel_cpu_or_gpu=True),
            "nvidia",
            "TensorrtExecutionProvider",
        ),
        (Hardware("linux", "x64", intel_cpu_or_gpu=True), "intel", OPENVINO),
        (Hardware("windows", "x64", amd_or_intel_gpu=True), "directml", DIRECTML),
        (Hardware("macos", "arm64"), None, "CoreMLExecutionProvider"),
        (Hardware("linux", "arm64"), None, CPU),
    ],
)
def test_acceleration_policy(hw: Hardware, pack: str | None, first: str) -> None:
    row = recommended(hw)
    assert row.pack == pack
    assert row.providers[0] == first
    assert row.providers[-1] == CPU


def test_select_providers() -> None:
    assert select_providers((CUDA, CPU), [CPU]) == [CPU]
    assert select_providers((CUDA,), [CUDA, CPU]) == [CUDA, CPU]
    assert select_providers((CUDA, CPU), [CUDA, CPU], reference=True) == [CPU]


def test_engine_process_announces_its_port(tmp_path: Path) -> None:
    env = {**os.environ, "OBF_SESSION_SECRET": "s3cret"}
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "openbikefit.engine",
            "--simulated",
            "--data-dir",
            str(tmp_path),
            "--log-level",
            "WARNING",
        ],
        stdout=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        assert proc.stdout is not None
        ready = json.loads(proc.stdout.readline())
        assert ready["event"] == "ready"
        assert "secret" not in ready  # the shell gave it: never echo it
        port = ready["port"]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=10) as r:
            assert json.loads(r.read()) == {"status": "ok"}
    finally:
        proc.terminate()
        proc.wait(timeout=10)
