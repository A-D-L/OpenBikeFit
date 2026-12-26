"""Choice of the ONNX Runtime execution provider (ARCHITECTURE.md §13).

The policy is data: a versioned table, testable without any GPU. The first matching row wins.
"""

from __future__ import annotations

import logging
import platform
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal, get_args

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


def select_providers(preferred: tuple[str, ...], available: list[str]) -> list[str]:
    """Providers to pass to ONNX Runtime, in order, CPU last."""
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


# --- the accelerator setting and the reference analysis (D12, issue #47) --------------------

AcceleratorMode = Literal["auto", "live", "cpu"]
ACCELERATOR_MODES: tuple[AcceleratorMode, ...] = get_args(AcceleratorMode)
DEFAULT_ACCELERATOR_MODE: AcceleratorMode = "auto"

# Providers that compute the reference analysis in FP32 (TF32 is off by default in the CUDA
# provider). TensorRT and Core ML are left out: they may compute in FP16.
FP32_REFERENCE_PROVIDERS = frozenset({CUDA, DIRECTML})

# (provider, model) pairs whose GPU/CPU gap was measured by ``obf-bench parity`` and passed:
# the result is committed as bench/results/parity__<model>__<device>.json. A test refuses any
# pair here without such a passing result. DirectML was measured on one card (GTX 970).
REFERENCE_VALIDATED: frozenset[tuple[str, str]] = frozenset({(DIRECTML, "rtmpose-m-halpe26")})

# Accelerators that run on a device that can fail on its own (driver reset, device removed).
ACCELERATORS = frozenset({CUDA, TENSORRT, DIRECTML, COREML, OPENVINO})


def parse_accelerator_mode(value: str | None) -> AcceleratorMode:
    """``OBF_ACCELERATOR``: auto (default), live (GPU for the live preview only) or cpu."""
    if value is None or not value.strip():
        return DEFAULT_ACCELERATOR_MODE
    mode = value.strip().lower()
    for known in ACCELERATOR_MODES:
        if mode == known:
            return known
    log.warning("unknown accelerator mode %r: using %s", value, DEFAULT_ACCELERATOR_MODE)
    return DEFAULT_ACCELERATOR_MODE


def live_providers(
    available: Sequence[str], gpus: Sequence[str], mode: AcceleratorMode
) -> tuple[str, ...]:
    """The live preview: the fastest provider (FP16 allowed), unless the CPU is imposed."""
    if mode == "cpu":
        return (CPU,)
    return auto_providers(available, gpus)


def reference_providers(
    available: Sequence[str],
    gpus: Sequence[str],
    mode: AcceleratorMode,
    model_id: str,
    validated: frozenset[tuple[str, str]] = REFERENCE_VALIDATED,
) -> tuple[str, ...]:
    """The analysis that produces recommendations: FP32 on a validated GPU, else on the CPU.

    The same automatic choice as the live preview, kept only when the provider computes in
    FP32 and its gap to the CPU was measured for this model (``validated``).
    """
    if mode != "auto":
        return (CPU,)
    first = auto_providers(available, gpus)[0]
    if first in FP32_REFERENCE_PROVIDERS and (first, model_id) in validated:
        return (first, CPU)
    return (CPU,)


def reference_cpu_threads(logical_cores: int | None, minimum: int) -> int:
    """CPU threads of the reference analysis: the cores the interface and decoding can spare.

    Two logical cores are left to the interface, video decoding and the live preview. The gain
    stops beyond ``REFERENCE_CPU_THREADS_MAX`` for models this size. The float results move
    slightly with the thread count (reduction order): ``obf-bench parity --threads`` measures it.
    """
    cores = logical_cores or minimum
    return max(minimum, min(REFERENCE_CPU_THREADS_MAX, cores - REFERENCE_CPU_THREADS_SPARED))


REFERENCE_CPU_THREADS_MAX = 8
REFERENCE_CPU_THREADS_SPARED = 2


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
