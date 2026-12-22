"""The reference analysis on a validated GPU, with the CPU as fallback (issue #47).

Every test runs without a GPU: sessions and processors are fakes.
"""

from __future__ import annotations

import importlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from openbikefit.adapters.inference import onnx
from openbikefit.adapters.inference.factory import on_one_provider
from openbikefit.adapters.inference.fake import SimulatedPoseProcessor
from openbikefit.adapters.inference.providers import (
    COREML,
    CPU,
    CUDA,
    DIRECTML,
    REFERENCE_VALIDATED,
    TENSORRT,
    live_providers,
    parse_accelerator_mode,
    reference_cpu_threads,
    reference_providers,
)
from openbikefit.adapters.inference.reference import CrashMarker, ReferenceProcessors
from openbikefit.application.ports import (
    AcceleratorLostError,
    Frame,
    PoseFrameProcessor,
    ProcessorInfo,
)
from openbikefit.application.use_cases.fallback import ProcessorChoice
from openbikefit.domain.skeleton import Pose

ort_state = importlib.import_module("onnxruntime.capi.onnxruntime_pybind11_state")

GTX = "NVIDIA GeForce GTX 970"
MODEL = "rtmpose-m-halpe26"
VALIDATED = frozenset({(DIRECTML, MODEL), (CUDA, MODEL)})
REPO = Path(__file__).resolve().parents[3]


# --- which providers -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("available", "gpus", "mode", "model", "expected"),
    [
        ([DIRECTML, CPU], [GTX], "auto", MODEL, (DIRECTML, CPU)),
        ([DIRECTML, CPU], [GTX], "live", MODEL, (CPU,)),  # GPU for the live preview only
        ([DIRECTML, CPU], [GTX], "cpu", MODEL, (CPU,)),
        ([DIRECTML, CPU], ["Microsoft Basic Display Adapter"], "auto", MODEL, (CPU,)),
        ([DIRECTML, CPU], [GTX], "auto", "rtmo-m", (CPU,)),  # never measured for this model
        ([CUDA, CPU], [GTX], "auto", MODEL, (CUDA, CPU)),
        ([TENSORRT, CUDA, CPU], [GTX], "auto", MODEL, (CUDA, CPU)),  # TensorRT: FP16 engines
        ([COREML, CPU], [], "auto", MODEL, (CPU,)),  # Core ML may compute in FP16
        ([CPU], [GTX], "auto", MODEL, (CPU,)),
    ],
)
def test_reference_providers(
    available: list[str], gpus: list[str], mode: Any, model: str, expected: tuple[str, ...]
) -> None:
    assert reference_providers(available, gpus, mode, model, VALIDATED) == expected


def test_an_unmeasured_gpu_stays_off_the_reference_analysis() -> None:
    assert reference_providers([DIRECTML, CPU], [GTX], "auto", MODEL, frozenset()) == (CPU,)


def test_live_mode_keeps_the_gpu_for_the_live_preview() -> None:
    assert live_providers([DIRECTML, CPU], [GTX], "live") == (DIRECTML, CPU)
    assert live_providers([DIRECTML, CPU], [GTX], "auto") == (DIRECTML, CPU)
    assert live_providers([DIRECTML, CPU], [GTX], "cpu") == (CPU,)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, "auto"), ("", "auto"), ("CPU", "cpu"), (" live ", "live"), ("gpu", "auto")],
)
def test_accelerator_mode(value: str | None, expected: str) -> None:
    assert parse_accelerator_mode(value) == expected


def test_an_unknown_accelerator_mode_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    parse_accelerator_mode("turbo")
    assert "unknown accelerator mode 'turbo'" in caplog.text


@pytest.mark.parametrize(
    ("cores", "expected"), [(None, 2), (2, 2), (4, 2), (6, 4), (12, 8), (32, 8)]
)
def test_reference_cpu_threads(cores: int | None, expected: int) -> None:
    assert reference_cpu_threads(cores, 2) == expected


def parity_problems(pairs: frozenset[tuple[str, str]], results: Path) -> list[str]:
    """Pairs without a committed, passing ``obf-bench parity`` result for that model and GPU."""
    devices = {DIRECTML: "dml", CUDA: "cuda"}
    problems: list[str] = []
    for provider, model in sorted(pairs):
        device = devices.get(provider)
        path = results / f"parity__{model}__{device}.json"
        if device is None or not path.is_file():
            problems.append(f"{provider} for {model}: no parity result")
            continue
        result = json.loads(path.read_text(encoding="utf-8"))
        if result.get("verdict", {}).get("passed") is not True:
            problems.append(f"{path.name} did not pass")
        elif (result.get("model"), result.get("provider")) != (model, provider):
            problems.append(f"{path.name} measured another model or provider")
    return problems


def test_every_validated_pair_has_a_passing_parity_result() -> None:
    """A GPU joins the reference analysis only with a committed, passing measurement."""
    assert parity_problems(REFERENCE_VALIDATED, REPO / "bench" / "results") == []


def test_the_parity_lock_refuses_unmeasured_or_failed_pairs(tmp_path: Path) -> None:
    failed = {"model": MODEL, "provider": DIRECTML, "verdict": {"passed": False}}
    (tmp_path / f"parity__{MODEL}__dml.json").write_text(json.dumps(failed), encoding="utf-8")
    assert parity_problems(
        frozenset({(DIRECTML, MODEL), (CUDA, MODEL), (COREML, MODEL)}), tmp_path
    ) == [
        f"{CUDA} for {MODEL}: no parity result",
        f"{COREML} for {MODEL}: no parity result",
        f"parity__{MODEL}__dml.json did not pass",
    ]
    passed = {**failed, "verdict": {"passed": True}}
    (tmp_path / f"parity__{MODEL}__dml.json").write_text(json.dumps(passed), encoding="utf-8")
    assert parity_problems(frozenset({(DIRECTML, MODEL)}), tmp_path) == []


# --- sessions --------------------------------------------------------------------------------


def test_onnxruntime_errors_are_known() -> None:
    # They derive from Exception, not RuntimeError: ``except RuntimeError`` missed them.
    assert not issubclass(ort_state.Fail, RuntimeError)
    assert ort_state.Fail in onnx.ORT_ERRORS
    assert ort_state.EPFail in onnx.ORT_ERRORS
    assert RuntimeError in onnx.ORT_ERRORS


def test_a_gpu_failing_to_open_with_an_onnxruntime_error_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tried: list[list[str]] = []

    def session(path: Path, providers: list[str], *_: Any) -> str:
        tried.append(providers)
        if providers != [CPU]:
            raise ort_state.Fail("DirectML: the device was removed (887A0005)")
        return "cpu session"

    monkeypatch.setattr(onnx, "_session", session)
    assert onnx.make_session(Path("model.onnx"), [DIRECTML, CPU]) == "cpu session"
    assert tried == [[DIRECTML, CPU], [CPU]]


class FakeSession:
    def __init__(self, provider: str, error: Exception | None = None) -> None:
        self._provider = provider
        self._error = error

    def get_providers(self) -> list[str]:
        return [self._provider, CPU] if self._provider != CPU else [CPU]

    def get_inputs(self) -> list[Any]:
        class Input:
            name = "input"

        return [Input()]

    def run(self, outputs: Any, feeds: dict[str, Any]) -> list[Any]:
        if self._error is not None:
            raise self._error
        return [np.zeros((1, 0, 5), np.float32), np.zeros((1, 0), np.int64)]


def test_a_gpu_failing_during_a_run_is_reported_as_lost() -> None:
    error = ort_state.Fail("887A0006 DXGI_ERROR_DEVICE_HUNG")
    with pytest.raises(AcceleratorLostError) as lost:
        onnx.run_session(FakeSession(DIRECTML, error), {})
    assert lost.value.provider == DIRECTML
    assert "887A0006" in lost.value.reason
    assert lost.value.__cause__ is error


def test_a_failing_cpu_run_is_not_hidden() -> None:
    with pytest.raises(ort_state.Fail):
        onnx.run_session(FakeSession(CPU, ort_state.Fail("bad input")), {})


def test_detector_and_pose_model_run_on_one_provider(tmp_path: Path) -> None:
    weights = tmp_path / "pose.onnx"
    weights.write_bytes(b"weights")
    built: list[list[str]] = []

    def build(providers: list[str]) -> PoseFrameProcessor:
        built.append(providers)
        # The detector's session fell back to the CPU; the pose model's opened on DirectML.
        detector = onnx.YoloxDetector(
            weights, providers, session_maker=lambda _p, prov: FakeSession(CPU)
        )
        return onnx.RTMPoseProcessor(
            MODEL,
            "halpe26",
            weights,
            detector,
            providers,
            session_maker=lambda _p, prov: FakeSession(prov[0]),
        )

    processor = on_one_provider(build, [DIRECTML, CPU])
    assert built == [[DIRECTML, CPU], [CPU]]
    assert processor.info.provider == CPU


# --- start again on the CPU ------------------------------------------------------------------


class FlakyGpu(SimulatedPoseProcessor):
    """Fails like a removed GPU after ``fail_at`` frames."""

    def __init__(self, fail_at: int) -> None:
        super().__init__()
        self.fail_at = fail_at
        self.frames = 0

    @property
    def info(self) -> ProcessorInfo:
        return ProcessorInfo("simulated", "0" * 64, DIRECTML, "fp32")

    def process(self, frame: Frame) -> Pose | None:
        self.frames += 1
        if self.frames > self.fail_at:
            raise AcceleratorLostError(DIRECTML, "device removed")
        return super().process(frame)


def test_a_lost_gpu_starts_the_run_again_on_the_fallback() -> None:
    cpu = SimulatedPoseProcessor()
    restarts: list[str] = []
    seen: list[str] = []

    def measure(processor: PoseFrameProcessor) -> str:
        seen.append(processor.info.provider)
        processor.process(Frame(np.zeros((2, 2, 3), np.uint8), 0.0, 0.0, "s", 0))
        processor.process(Frame(np.zeros((2, 2, 3), np.uint8), 0.1, 0.1, "s", 1))
        return processor.info.provider

    choice = ProcessorChoice(lambda: FlakyGpu(1), lambda: cpu)
    assert choice.run(measure, lambda: restarts.append("restart")) == "none"
    assert seen == [DIRECTML, "none"]
    assert restarts == ["restart"]


def test_without_a_fallback_the_lost_gpu_is_an_error() -> None:
    def measure(processor: PoseFrameProcessor) -> None:
        processor.process(Frame(np.zeros((2, 2, 3), np.uint8), 0.0, 0.0, "s", 0))

    with pytest.raises(AcceleratorLostError):
        ProcessorChoice(lambda: FlakyGpu(0)).run(measure)
    with pytest.raises(AcceleratorLostError):  # the fallback fails too
        ProcessorChoice(lambda: FlakyGpu(0), lambda: FlakyGpu(0)).run(measure)


# --- crash marker and sticky fallback --------------------------------------------------------


class Built:
    """Builds simulated processors that report the providers they were asked for."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, providers: tuple[str, ...]) -> PoseFrameProcessor:
        self.calls.append(providers)
        first = providers[0]

        class OnProvider(SimulatedPoseProcessor):
            @property
            def info(self) -> ProcessorInfo:
                return ProcessorInfo(MODEL, "0" * 64, first, "fp32")

        return OnProvider()


def _marker(tmp_path: Path) -> CrashMarker:

    return CrashMarker(
        tmp_path / "accelerator-run.json", lambda: datetime(2026, 12, 21, tzinfo=UTC)
    )


def test_the_marker_is_left_only_while_the_gpu_runs(tmp_path: Path) -> None:
    marker = _marker(tmp_path)
    reference = ReferenceProcessors(Built(), lambda: (DIRECTML, CPU), marker)
    gpu = reference.get()
    with reference.guard(gpu.info):
        assert marker.path.is_file()
        assert json.loads(marker.path.read_text(encoding="utf-8"))["provider"] == DIRECTML
    assert not marker.path.exists()
    with pytest.raises(ValueError, match="no rider"), reference.guard(gpu.info):
        raise ValueError("no rider")  # a handled error: the engine survived it
    assert not marker.path.exists()
    with reference.guard(reference.cpu().info):
        assert not marker.path.exists()


def test_a_run_that_never_ended_puts_the_analysis_on_the_cpu(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    marker = _marker(tmp_path)
    marker.arm(ProcessorInfo(MODEL, "0" * 64, DIRECTML, "fp32"))  # then the driver crashed
    built = Built()
    reference = ReferenceProcessors(built, lambda: (DIRECTML, CPU), marker)
    assert "stopped during an analysis on DmlExecutionProvider" in caplog.text
    assert reference.degraded == "crash"
    assert reference.get().info.provider == CPU
    status = reference.status()
    assert status.provider == CPU
    assert status.crashed is not None
    assert status.crashed.provider == DIRECTML
    reference.retry()
    assert not marker.path.exists()
    assert reference.degraded is None
    assert reference.get().info.provider == DIRECTML
    assert built.calls == [(CPU,), (DIRECTML, CPU)]


def test_a_malformed_marker_still_counts(tmp_path: Path) -> None:
    marker = _marker(tmp_path)
    marker.path.write_text("{", encoding="utf-8")
    assert ReferenceProcessors(Built(), lambda: (DIRECTML, CPU), marker).degraded == "crash"


def test_after_a_lost_gpu_the_next_analyses_stay_on_the_cpu(tmp_path: Path) -> None:
    built = Built()
    reference = ReferenceProcessors(built, lambda: (DIRECTML, CPU), _marker(tmp_path))
    assert reference.get().info.provider == DIRECTML
    assert reference.fallback().info.provider == CPU
    assert reference.degraded == "lost"
    assert reference.get().info.provider == CPU
    assert built.calls == [(DIRECTML, CPU), (CPU,)]


def test_a_gpu_that_opened_on_the_cpu_is_not_built_twice(tmp_path: Path) -> None:
    built = Built()
    reference = ReferenceProcessors(built, lambda: (CPU,), _marker(tmp_path))
    assert reference.get() is reference.cpu()
    assert built.calls == [(CPU,)]
