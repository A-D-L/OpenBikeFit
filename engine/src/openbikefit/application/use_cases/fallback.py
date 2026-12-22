"""Start a run on the GPU, start it again on the CPU if the GPU fails (issue #47).

A keypoint track never mixes two accelerators: after a failure the work starts again from the
first frame, never from where it stopped.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass

from openbikefit.application.ports import AcceleratorLostError, PoseFrameProcessor, ProcessorInfo

log = logging.getLogger(__name__)

# Held around each run on a processor. The composition root leaves a crash marker there while
# a GPU runs: a crash of the driver can take the whole process down, with no exception.
RunGuard = Callable[[ProcessorInfo], AbstractContextManager[object]]


def no_guard(info: ProcessorInfo) -> AbstractContextManager[object]:
    del info
    return nullcontext()


@dataclass(frozen=True, slots=True)
class ProcessorChoice:
    """The processor a run starts on, and the CPU one it starts again on if the GPU fails."""

    processor: Callable[[], PoseFrameProcessor]
    fallback: Callable[[], PoseFrameProcessor] | None = None
    guard: RunGuard = no_guard

    def run[T](
        self,
        measure: Callable[[PoseFrameProcessor], T],
        restarting: Callable[[], None] | None = None,
    ) -> T:
        """``measure`` on the processor; again from the start on the fallback if the GPU fails.

        ``restarting`` is called before the second run (progress back to zero). Without a
        fallback, or if the fallback fails too, the error propagates.
        """
        fallback = self.fallback
        processor = self.processor()
        try:
            with self.guard(processor.info):
                return measure(processor)
        except AcceleratorLostError as e:
            if fallback is None:
                raise
            log.warning(
                "accelerator %s lost (%s): starting again from the beginning on the CPU",
                e.provider,
                e.reason,
            )
        if restarting is not None:
            restarting()
        cpu = fallback()
        with self.guard(cpu.info):
            return measure(cpu)
