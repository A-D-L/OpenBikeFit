"""Pose model installation in the background, with progress events (first launch, settings)."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from openbikefit.adapters.api.hub import Hub
from openbikefit.adapters.api.schemas import (
    EventMessage,
    ModelDoneEvent,
    ModelDonePayload,
    ModelProgressEvent,
    ModelProgressPayload,
)
from openbikefit.domain.errors import ConflictError, DomainError

log = logging.getLogger(__name__)

Progress = Callable[[int, int | None], None]
Install = Callable[[str, Progress], object]
PROGRESS_MIN_STEP = 0.01


class ModelInstaller:
    """One download at a time; ``install`` returns at once, the result comes as events."""

    def __init__(
        self,
        install: Install,
        events: Hub[EventMessage],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._install = install
        self._events = events
        self._clock = clock
        self._running: set[str] = set()
        self._progress: dict[str, float | None] = {}
        self._errors: dict[str, str] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="obf-model")

    def installing(self, model_id: str) -> bool:
        with self._lock:
            return model_id in self._running

    def progress(self, model_id: str) -> float | None:
        """Fraction downloaded while installing; None when unknown or idle."""
        with self._lock:
            return self._progress.get(model_id) if model_id in self._running else None

    def error(self, model_id: str) -> str | None:
        """Why the last installation of ``model_id`` failed, until the next attempt."""
        with self._lock:
            return self._errors.get(model_id)

    def install(self, model_id: str) -> None:
        with self._lock:
            if self._running:
                raise ConflictError("a model is already being installed")
            self._running.add(model_id)
            self._progress[model_id] = 0.0
            self._errors.pop(model_id, None)
        self._pool.submit(self._run, model_id)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _run(self, model_id: str) -> None:
        last = [-1.0]

        def progress(done: int, total: int | None) -> None:
            p = min(1.0, done / total) if total else None
            with self._lock:
                self._progress[model_id] = p
            if p is None or p - last[0] >= PROGRESS_MIN_STEP:
                last[0] = p if p is not None else last[0]
                self._publish_progress(model_id, p)

        error: str | None = None
        try:
            self._install(model_id, progress)
        except DomainError as e:
            error = str(e)
        except OSError as e:  # network or disk: the user can retry
            error = f"download failed: {e}"
        except Exception as e:
            log.exception("installing model %s crashed", model_id)
            error = f"internal error: {type(e).__name__}"
        finally:
            with self._lock:
                self._running.discard(model_id)
                if error:
                    self._errors[model_id] = error
        if error:
            log.warning("installing model %s failed: %s", model_id, error)
        self._events.publish(
            ModelDoneEvent(
                ts=self._clock(), payload=ModelDonePayload(model_id=model_id, error=error)
            )
        )

    def _publish_progress(self, model_id: str, progress: float | None) -> None:
        self._events.publish(
            ModelProgressEvent(
                ts=self._clock(),
                payload=ModelProgressPayload(model_id=model_id, progress=progress),
            )
        )
