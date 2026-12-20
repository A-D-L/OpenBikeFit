"""Build a pose processor from the registry. Adding a model = adding a runtime here (O of SOLID)."""

from __future__ import annotations

from collections.abc import Callable

from openbikefit.adapters.inference.onnx import (
    RTMOProcessor,
    RTMPoseProcessor,
    YoloxDetector,
    default_providers,
)
from openbikefit.adapters.inference.providers import CPU
from openbikefit.adapters.inference.registry import ModelEntry, ModelRegistry
from openbikefit.application.ports import PoseFrameProcessor
from openbikefit.domain.errors import NotFoundError

DEFAULT_MODEL = "rtmpose-m-halpe26"
SUPPORTED_RUNTIMES = frozenset({"rtmpose", "rtmo"})


def _rtmpose(
    reg: ModelRegistry, e: ModelEntry, providers: list[str], detect_every: int
) -> PoseFrameProcessor:
    if e.detector is None or e.schema is None:
        raise NotFoundError(f"model {e.id} lacks a detector or schema in the manifest")
    detector = YoloxDetector(reg.require(e.detector), providers)
    return RTMPoseProcessor(
        model_id=e.id,
        schema=e.schema,
        pose_path=reg.require(e.id),
        detector=detector,
        providers=providers,
        input_size=e.input_size or (192, 256),
        detect_every=detect_every,
    )


def _rtmo(
    reg: ModelRegistry, e: ModelEntry, providers: list[str], detect_every: int
) -> PoseFrameProcessor:
    del detect_every
    return RTMOProcessor(
        model_id=e.id,
        path=reg.require(e.id),
        providers=providers,
        schema=e.schema or "coco17",
        input_size=e.input_size or (640, 640),
    )


BUILDERS: dict[str, Callable[[ModelRegistry, ModelEntry, list[str], int], PoseFrameProcessor]] = {
    "rtmpose": _rtmpose,
    "rtmo": _rtmo,
}


def build_processor(
    registry: ModelRegistry,
    model_id: str = DEFAULT_MODEL,
    preferred: tuple[str, ...] = (CPU,),
    reference: bool = False,
    detect_every: int = 15,
) -> PoseFrameProcessor:
    entry = registry.entry(model_id)
    builder = BUILDERS.get(entry.runtime)
    if builder is None:
        raise NotFoundError(
            f"runtime {entry.runtime!r} of {model_id} is not supported by the engine"
        )
    return builder(registry, entry, default_providers(preferred, reference), detect_every)
