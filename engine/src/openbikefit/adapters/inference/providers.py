"""Choice of the ONNX Runtime execution provider (ARCHITECTURE.md §13).

The policy is data: a versioned table, testable without any GPU. The first matching row wins.
"""

from __future__ import annotations

from dataclasses import dataclass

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
