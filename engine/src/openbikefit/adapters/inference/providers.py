"""Choice of the ONNX Runtime execution provider (ARCHITECTURE.md §13).

The policy is data: a versioned table, testable without any GPU. The first matching row wins.
"""

from __future__ import annotations

import logging
import platform
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass

log = logging.getLogger(__name__)

CPU = "CPUExecutionProvider"
CUDA = "CUDAExecutionProvider"
TENSORRT = "TensorrtExecutionProvider"
OPENVINO = "OpenVINOExecutionProvider"
DIRECTML = "DmlExecutionProvider"
COREML = "CoreMLExecutionProvider"

POLICY_VERSION = 1


@dataclass(frozen=True, slots=True)
class Hardware:
    os: str  # "windows", "linux", "macos"
    arch: str  # "x64", "arm64"
    nvidia_gpu: bool = False
    intel_cpu_or_gpu: bool = False
    amd_or_intel_gpu: bool = False


@dataclass(frozen=True, slots=True)
class PolicyRow:
    pack: str | None  # acceleration pack to offer, None = nothing to download
    providers: tuple[str, ...]  # preferred order, CPU always last

    def matches(self, hw: Hardware) -> bool:
        match self.pack:
            case "nvidia":
                return hw.nvidia_gpu and hw.os in ("windows", "linux") and hw.arch == "x64"
            case "intel":
                return hw.intel_cpu_or_gpu and hw.arch == "x64"
            case "directml":
                return hw.os == "windows" and hw.amd_or_intel_gpu
            case "macos":
                return hw.os == "macos"
            case _:
                return True


POLICY: tuple[PolicyRow, ...] = (
    PolicyRow("nvidia", (TENSORRT, CUDA, CPU)),
    PolicyRow("intel", (OPENVINO, CPU)),
    PolicyRow("directml", (DIRECTML, CPU)),
    PolicyRow("macos", (COREML, CPU)),
    PolicyRow(None, (CPU,)),
)


def recommended(hw: Hardware) -> PolicyRow:
    row = next(r for r in POLICY if r.matches(hw))
    return PolicyRow(None if row.pack == "macos" else row.pack, row.providers)


def select_providers(
    preferred: tuple[str, ...], available: list[str], reference: bool = False
) -> list[str]:
    """Providers to pass to ONNX Runtime, in order.

    ``reference`` forces FP32 on CPU, for the analysis that produces recommendations (D12).
    """
    if reference:
        return [CPU]
    chosen = [p for p in preferred if p in available]
    if CPU not in chosen:
        chosen.append(CPU)
    return chosen


# --- automatic choice for the installed engine ----------------------------------------------

# Display adapters that are not a GPU: DirectML would run on the CPU through them, slower than
# the CPU provider itself.
SOFTWARE_ADAPTERS = ("microsoft basic", "remote display", "remotefx", "virtual", "hyper-v")
GPU_QUERY_TIMEOUT_S = 10.0


def real_gpus(adapters: Sequence[str]) -> list[str]:
    """Display adapters that are actual GPUs."""
    return [a for a in adapters if a and not any(s in a.lower() for s in SOFTWARE_ADAPTERS)]


def auto_providers(available: Sequence[str], gpus: Sequence[str]) -> tuple[str, ...]:
    """Fastest usable provider first, CPU last: what the live preview runs on.

    CUDA when its pack is installed; DirectML (Windows installer) only with a real GPU; CoreML
    on macOS. TensorRT is left out: it compiles each model for minutes on first use.
    """
    if CUDA in available:
        return (CUDA, CPU)
    if DIRECTML in available and real_gpus(gpus):
        return (DIRECTML, CPU)
    if COREML in available:
        return (COREML, CPU)
    return (CPU,)


def windows_display_adapters(
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> list[str]:
    """Names of the display adapters (Windows); empty elsewhere or when the query fails."""
    if platform.system() != "Windows":
        return []
    command = "(Get-CimInstance Win32_VideoController).Name"
    try:
        done = run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=GPU_QUERY_TIMEOUT_S,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("could not list display adapters: %s", e)
        return []
    return [line.strip() for line in done.stdout.splitlines() if line.strip()]
