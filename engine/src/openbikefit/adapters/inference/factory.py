"""Build a pose processor from the registry. Adding a model = adding a runtime here (O of SOLID)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from functools import partial

from openbikefit.adapters.inference.onnx import (
    CPU_THREADS,
    RTMOProcessor,
    RTMPoseProcessor,
    SessionMaker,
    YoloxDetector,
    default_providers,
    make_session,
)
from openbikefit.adapters.inference.providers import CPU
from openbikefit.adapters.inference.registry import ModelEntry, ModelRegistry
from openbikefit.application.ports import PoseFrameProcessor
from openbikefit.domain.errors import NotFoundError

log = logging.getLogger(__name__)

DEFAULT_MODEL = "rtmpose-m-halpe26"
SUPPORTED_RUNTIMES = frozenset({"rtmpose", "rtmo"})


def _rtmpose(
    reg: ModelRegistry,
    e: ModelEntry,
    providers: list[str],
    detect_every: int,
    session_maker: SessionMaker,
) -> RTMPoseProcessor:
    if e.detector is None or e.schema is None:
        raise NotFoundError(f"model {e.id} lacks a detector or schema in the manifest")
    detector = YoloxDetector(reg.require(e.detector), providers, session_maker=session_maker)
    return RTMPoseProcessor(
        model_id=e.id,
        schema=e.schema,
        pose_path=reg.require(e.id),
        detector=detector,
        providers=providers,
        input_size=e.input_size or (192, 256),
        detect_every=detect_every,
        session_maker=session_maker,
    )


def _rtmo(
    reg: ModelRegistry,
    e: ModelEntry,
    providers: list[str],
    detect_every: int,
    session_maker: SessionMaker,
) -> RTMOProcessor:
    del detect_every
    return RTMOProcessor(
        model_id=e.id,
        path=reg.require(e.id),
        providers=providers,
        schema=e.schema or "coco17",
        input_size=e.input_size or (640, 640),
        session_maker=session_maker,
    )


Builder = Callable[[ModelRegistry, ModelEntry, list[str], int, SessionMaker], PoseFrameProcessor]
BUILDERS: dict[str, Builder] = {
    "rtmpose": _rtmpose,
    "rtmo": _rtmo,
}


def on_one_provider(
    build: Callable[[list[str]], PoseFrameProcessor], providers: list[str]
) -> PoseFrameProcessor:
    """Build on ``providers``; rebuild on the CPU if the sessions ended up on different ones.

    A detector that fell back to the CPU while the pose model stayed on the GPU would mix two
    accelerators in one track and make its provenance wrong: never keep such a processor.
    """
    processor = build(providers)
    used = _session_providers(processor)
    if len(set(used)) <= 1 or providers == [CPU]:
        return processor
    log.warning("sessions on different providers (%s): all on the CPU", ", ".join(used))
    return build([CPU])


def _session_providers(processor: PoseFrameProcessor) -> tuple[str, ...]:
    if isinstance(processor, RTMPoseProcessor | RTMOProcessor):
        return processor.session_providers
    return (processor.info.provider,)


def build_processor(
    registry: ModelRegistry,
    model_id: str = DEFAULT_MODEL,
    preferred: tuple[str, ...] = (CPU,),
    detect_every: int = 15,
    cpu_threads: int = CPU_THREADS,
    session_maker: SessionMaker | None = None,
) -> PoseFrameProcessor:
    """The processor of ``model_id`` on the first available of ``preferred`` (CPU last).

    The detector and the pose model always run on the same provider (``on_one_provider``).
    """
    entry = registry.entry(model_id)
    builder = BUILDERS.get(entry.runtime)
    if builder is None:
        raise NotFoundError(
            f"runtime {entry.runtime!r} of {model_id} is not supported by the engine"
        )
    maker = session_maker or partial(make_session, threads=cpu_threads)

    def build(providers: list[str]) -> PoseFrameProcessor:
        return builder(registry, entry, providers, detect_every, maker)

    return on_one_provider(build, default_providers(preferred))
