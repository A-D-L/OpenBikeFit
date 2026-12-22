"""The processors of the reference analysis: on the GPU when validated, the CPU otherwise.

After a GPU failure the analysis runs on the CPU until the user asks to try the GPU again. A
crash of the graphics driver can take the whole engine down without any Python exception: a
marker file is written in the data folder while the GPU runs and removed afterwards. Found at
start-up, it means the last GPU run never ended, so the analysis starts on the CPU (issue #47).
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from openbikefit.adapters.inference.providers import ACCELERATORS, CPU
from openbikefit.application.ports import PoseFrameProcessor, ProcessorInfo

log = logging.getLogger(__name__)

CRASH_MARKER_FILE = "accelerator-run.json"
UNKNOWN = "unknown"

Degraded = Literal["crash", "lost"]  # the engine died on the GPU / the GPU failed in a run


@dataclass(frozen=True, slots=True)
class GpuRun:
    """A run on the GPU: written before it starts, removed when it ends."""

    provider: str
    model_id: str
    started_at: str


class CrashMarker:
    def __init__(self, path: Path, now: Callable[[], datetime]) -> None:
        self._path = path
        self._now = now

    @property
    def path(self) -> Path:
        return self._path

    def arm(self, info: ProcessorInfo) -> None:
        run = GpuRun(info.provider, info.model_id, self._now().isoformat(timespec="seconds"))
        self._path.parent.mkdir(parents=True, exist_ok=True)
        partial = self._path.with_suffix(".tmp")
        partial.write_text(
            json.dumps(
                {"provider": run.provider, "model_id": run.model_id, "started_at": run.started_at}
            ),
            encoding="utf-8",
        )
        partial.replace(self._path)

    def clear(self) -> None:
        self._path.unlink(missing_ok=True)

    def read(self) -> GpuRun | None:
        """The run that never ended, if any (an unreadable marker still counts)."""
        try:
            text = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as e:
            log.warning("unreadable GPU run marker %s: %s", self._path, e)
            return GpuRun(UNKNOWN, UNKNOWN, "")
        try:
            data = json.loads(text)
            return GpuRun(str(data["provider"]), str(data["model_id"]), str(data["started_at"]))
        except (ValueError, KeyError, TypeError) as e:
            log.warning("malformed GPU run marker %s: %s", self._path, e)
            return GpuRun(UNKNOWN, UNKNOWN, "")


@dataclass(frozen=True, slots=True)
class ReferenceStatus:
    provider: str  # what the next analysis starts on
    degraded: Degraded | None
    crashed: GpuRun | None  # the GPU run the engine did not survive


class ReferenceProcessors:
    """Builds the reference processors lazily and owns the GPU → CPU fallback.

    ``build`` makes a processor on the given providers; ``providers`` is the preferred choice
    (``reference_providers``, CPU last).
    """

    def __init__(
        self,
        build: Callable[[tuple[str, ...]], PoseFrameProcessor],
        providers: Callable[[], tuple[str, ...]],
        marker: CrashMarker,
    ) -> None:
        self._build = build
        self._providers = providers
        self._marker = marker
        self._lock = threading.RLock()
        self._preferred: PoseFrameProcessor | None = None
        self._cpu: PoseFrameProcessor | None = None
        self._lost = False
        self._crashed = marker.read()
        if self._crashed is not None:
            log.warning(
                "the engine stopped during an analysis on %s (%s, started %s): analyses run on "
                "the CPU until the GPU is tried again (remove %s or use the interface)",
                self._crashed.provider,
                self._crashed.model_id,
                self._crashed.started_at,
                marker.path,
            )

    @property
    def degraded(self) -> Degraded | None:
        with self._lock:
            if self._crashed is not None:
                return "crash"
            return "lost" if self._lost else None

    def get(self) -> PoseFrameProcessor:
        """The processor an analysis starts on."""
        with self._lock:
            if self.degraded is not None:
                return self.cpu()
            if self._preferred is None:
                self._preferred = self._build(self._providers())
                if self._preferred.info.provider == CPU:
                    self._cpu = self._cpu or self._preferred
            return self._preferred

    def cpu(self) -> PoseFrameProcessor:
        with self._lock:
            if self._cpu is None:
                self._cpu = self._build((CPU,))
            return self._cpu

    def fallback(self) -> PoseFrameProcessor:
        """The GPU failed: the CPU processor, for this run and the next ones."""
        with self._lock:
            self._lost = True
            self._preferred = None  # frees the GPU sessions
            return self.cpu()

    def retry(self) -> None:
        """Try the GPU again at the next analysis."""
        with self._lock:
            self._marker.clear()
            self._crashed = None
            self._lost = False
            self._preferred = None
        log.info("the GPU will be tried again for the next analysis")

    @contextmanager
    def guard(self, info: ProcessorInfo) -> Generator[None]:
        """Leaves the crash marker while a run is on an accelerator."""
        if info.provider not in ACCELERATORS:
            yield
            return
        self._marker.arm(info)
        try:
            yield
        finally:
            self._marker.clear()

    def status(self) -> ReferenceStatus:
        with self._lock:
            degraded = self.degraded
            if degraded is not None:
                provider = CPU
            elif self._preferred is not None:
                provider = self._preferred.info.provider
            else:
                provider = self._providers()[0]
            return ReferenceStatus(provider, degraded, self._crashed)
