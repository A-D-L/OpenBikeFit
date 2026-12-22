"""Automatic accelerator choice for the live preview, testable without any GPU (§13)."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any

import pytest
from openbikefit.adapters.inference import onnx
from openbikefit.adapters.inference.providers import (
    COREML,
    CPU,
    CUDA,
    DIRECTML,
    auto_providers,
    real_gpus,
    windows_display_adapters,
)
from openbikefit.bootstrap import log_to_file

GTX = "NVIDIA GeForce GTX 970"
BASIC = "Microsoft Basic Display Adapter"


def test_software_adapters_are_not_gpus() -> None:
    assert real_gpus([GTX, BASIC, "Microsoft Remote Display Adapter", ""]) == [GTX]


@pytest.mark.parametrize(
    ("available", "gpus", "expected"),
    [
        ([DIRECTML, CPU], [GTX], (DIRECTML, CPU)),  # Windows installer, any DirectX 12 GPU
        ([DIRECTML, CPU], [BASIC], (CPU,)),  # no real GPU: DirectML would be slower
        ([DIRECTML, CPU], [], (CPU,)),
        ([CUDA, DIRECTML, CPU], [GTX], (CUDA, CPU)),  # an NVIDIA pack wins when installed
        ([COREML, CPU], [], (COREML, CPU)),  # macOS
        ([CPU], [GTX], (CPU,)),  # CPU-only build
    ],
)
def test_auto_providers(available: list[str], gpus: list[str], expected: tuple[str, ...]) -> None:
    assert auto_providers(available, gpus) == expected


def test_display_adapters_query(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("platform.system", lambda: "Windows")

    def run(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        assert args[0] == "powershell"
        return subprocess.CompletedProcess(args, 0, f"{GTX}\r\n\r\n{BASIC}\r\n", "")

    assert windows_display_adapters(run) == [GTX, BASIC]

    def broken(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(args, 10)

    assert windows_display_adapters(broken) == []


def test_display_adapters_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("platform.system", lambda: "Linux")
    assert windows_display_adapters() == []


def test_a_failing_accelerator_falls_back_to_the_cpu(monkeypatch: pytest.MonkeyPatch) -> None:
    tried: list[list[str]] = []

    def session(path: Path, providers: list[str], *_: Any) -> str:
        tried.append(providers)
        if providers != [CPU]:
            raise RuntimeError("no DirectX 12 device")
        return "cpu session"

    monkeypatch.setattr(onnx, "_session", session)
    assert onnx.make_session(Path("model.onnx"), [DIRECTML, CPU]) == "cpu session"
    assert tried == [[DIRECTML, CPU], [CPU]]


def test_a_failing_cpu_session_is_not_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    def session(path: Path, providers: list[str], *_: Any) -> str:
        raise RuntimeError("corrupt model")

    monkeypatch.setattr(onnx, "_session", session)
    with pytest.raises(RuntimeError, match="corrupt"):
        onnx.make_session(Path("model.onnx"), [CPU])


def test_engine_log_goes_to_the_data_folder(tmp_path: Path) -> None:
    path = log_to_file(tmp_path)
    root = logging.getLogger()
    handler = root.handlers[-1]
    try:
        logging.getLogger("openbikefit.test").warning("phone video: 1280x720 at 29.8 frames/s")
        handler.flush()
        assert path == tmp_path / "logs" / "engine.log"
        assert "29.8 frames/s" in path.read_text(encoding="utf-8")
    finally:
        root.removeHandler(handler)
        handler.close()
