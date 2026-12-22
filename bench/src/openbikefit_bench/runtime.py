"""Execution environment: providers, thread limits, low priority, GPU guard, fingerprint."""

from __future__ import annotations

import platform
import sys
from typing import Any, Literal

import onnxruntime as ort
import psutil

Device = Literal["cpu", "dml", "cuda"]

CPU_THREADS = 2
# Processes that must not compete with a GPU benchmark (they would stutter or crash).
GPU_BUSY_PROCESSES = frozenset({"zwiftapp.exe", "zwiftlauncher.exe", "zwift.exe"})

PROVIDERS: dict[Device, str] = {
    "cpu": "CPUExecutionProvider",
    "dml": "DmlExecutionProvider",
    "cuda": "CUDAExecutionProvider",
}


class GpuBusyError(RuntimeError):
    """Raised when a GPU run is requested while a protected application is open."""


def running_gpu_apps() -> list[str]:
    names: list[str] = []
    for proc in psutil.process_iter(["name"]):
        name = (proc.info.get("name") or "").lower()
        if name in GPU_BUSY_PROCESSES:
            names.append(name)
    return names


def ensure_gpu_free() -> None:
    busy = running_gpu_apps()
    if busy:
        raise GpuBusyError(f"GPU benchmark refused: {', '.join(busy)} is running")


def lower_priority() -> None:
    proc = psutil.Process()
    if sys.platform == "win32":
        proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    else:
        proc.nice(10)


def session(model_path: str, device: Device) -> ort.InferenceSession:
    if device != "cpu":
        ensure_gpu_free()
    available = ort.get_available_providers()
    provider = PROVIDERS[device]
    if provider not in available:
        raise RuntimeError(f"{provider} not available (have {available})")
    options = ort.SessionOptions()
    options.intra_op_num_threads = CPU_THREADS
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    if device == "dml":
        options.enable_mem_pattern = False
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    providers = [provider, "CPUExecutionProvider"] if device != "cpu" else [provider]
    return ort.InferenceSession(model_path, sess_options=options, providers=providers)


def fingerprint(device: Device) -> dict[str, Any]:
    info: dict[str, Any] = {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": platform.processor(),
        "cpu_cores_logical": psutil.cpu_count(logical=True),
        "ram_gb": round(psutil.virtual_memory().total / 2**30, 1),
        "onnxruntime": ort.__version__,
        "providers_available": ort.get_available_providers(),
        "device": device,
        "intra_op_threads": CPU_THREADS,
    }
    return info
