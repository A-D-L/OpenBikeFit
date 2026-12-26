"""One computation at a time on the GPU, the analysis first (issue #67).

The live preview and the analysis each have their own sessions and threads. Both at once on the
same card took the graphics driver down, and the engine with it. Every session on an accelerator
is therefore opened and run in turn, and the live preview stands aside while an analysis is
using the card: it shows the picture without the skeleton until then.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from openbikefit.adapters.inference.providers import ACCELERATORS

# The live preview comes back once the analysis has left the card alone this long: longer than
# the work between two frames, shorter than the time it takes to notice a paused analysis.
STAND_ASIDE_S = 1.0

SessionMaker = Callable[[Path, list[str]], Any]


class GpuTurns:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._card = threading.Lock()
        self._analysis_used_at = float("-inf")

    def live_may_run(self) -> bool:
        return self._clock() - self._analysis_used_at > STAND_ASIDE_S

    @contextmanager
    def _turn(self, analysis: bool) -> Generator[None]:
        if analysis:
            self._analysis_used_at = self._clock()  # said before waiting: the live gives way
        with self._card:
            try:
                yield
            finally:
                if analysis:
                    self._analysis_used_at = self._clock()

    def sessions(self, make: SessionMaker, *, analysis: bool) -> SessionMaker:
        """``make``, with the sessions that end up on an accelerator taking turns."""

        def made(path: Path, providers: list[str]) -> Any:
            if not ACCELERATORS.intersection(providers):
                return make(path, providers)
            with self._turn(analysis):
                session = make(path, providers)
            if str(session.get_providers()[0]) not in ACCELERATORS:
                return session  # it fell back to the CPU
            return _TurnSession(session, lambda: self._turn(analysis))

        return made


class _TurnSession:
    """An ``InferenceSession`` that waits for its turn to run."""

    def __init__(self, inner: Any, turn: Callable[[], Any]) -> None:
        self._inner = inner
        self._turn = turn

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def run(self, outputs: Any, feeds: Any) -> Any:
        with self._turn():
            return self._inner.run(outputs, feeds)
