"""Background jobs, one at a time (the CPU is the bottleneck), progress as events.

Analyses, and playback copies prepared for older captures (issue #42).
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Literal

from openbikefit.adapters.api.hub import Hub
from openbikefit.adapters.api.schemas import (
    EventMessage,
    JobDoneEvent,
    JobDonePayload,
    JobFailedEvent,
    JobFailedPayload,
    JobProgressEvent,
    JobProgressPayload,
)
from openbikefit.application.use_cases.analyze_video import (
    AnalyzeVideo,
    AnalyzeVideoRequest,
)
from openbikefit.application.use_cases.playback import PreparePlayback
from openbikefit.domain.errors import DomainError, NotFoundError, UnavailableError

log = logging.getLogger(__name__)

Status = Literal["queued", "running", "done", "failed"]
PROGRESS_MIN_STEP = 0.01

Progress = Callable[[float], None]
Work = Callable[[Progress], tuple[str, str]]  # → (session id, capture id)


@dataclass(frozen=True, slots=True)
class Job:
    id: str
    status: Status
    progress: float = 0.0
    error: str | None = None
    session_id: str | None = None
    capture_id: str | None = None


class JobManager:
    def __init__(
        self,
        analyze: Callable[[], AnalyzeVideo],
        events: Hub[EventMessage],
        clock: Callable[[], float] = time.time,
        prepare: Callable[[], PreparePlayback] | None = None,
    ) -> None:
        self._analyze = analyze
        self._prepare = prepare
        self._events = events
        self._clock = clock
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="obf-job")

    def submit(self, request: AnalyzeVideoRequest) -> Job:
        def work(progress: Progress) -> tuple[str, str]:
            response = self._analyze().execute(request, progress)
            return response.session_id, response.capture_id

        return self._queue(work, "analysis")

    def submit_playback(self, capture_id: str) -> Job:
        """Prepare the playback copy of a capture; refused at once if it cannot have one."""
        if self._prepare is None:
            raise UnavailableError("playback copies are not available in this engine")
        prepare = self._prepare
        prepare().check(capture_id)

        def work(progress: Progress) -> tuple[str, str]:
            capture = prepare().execute(capture_id, progress)
            return capture.session_id, capture.id

        return self._queue(work, "playback")

    def _queue(self, work: Work, kind: str) -> Job:
        job = Job(id=uuid.uuid4().hex, status="queued")
        with self._lock:
            self._jobs[job.id] = job
        self._pool.submit(self._run, job.id, work, kind)
        return job

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise NotFoundError(f"job {job_id} not found")
        return job

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _update(self, job_id: str, **changes: object) -> Job:
        with self._lock:
            job = replace(self._jobs[job_id], **changes)  # type: ignore[arg-type]
            self._jobs[job_id] = job
            return job

    def _run(self, job_id: str, work: Work, kind: str) -> None:
        self._update(job_id, status="running")
        last = [0.0]

        def progress(p: float) -> None:
            if abs(p - last[0]) >= PROGRESS_MIN_STEP or p >= 1.0:  # back to 0: restarted
                last[0] = p
                self._update(job_id, progress=p)
                self._events.publish(
                    JobProgressEvent(
                        ts=self._clock(), payload=JobProgressPayload(job_id=job_id, progress=p)
                    )
                )

        try:
            session_id, capture_id = work(progress)
        except DomainError as e:
            self._fail(job_id, kind, str(e))
            return
        except Exception as e:
            log.exception("%s job %s crashed", kind, job_id)
            self._fail(job_id, kind, f"internal error: {type(e).__name__}")
            return
        self._update(
            job_id, status="done", progress=1.0, session_id=session_id, capture_id=capture_id
        )
        self._events.publish(
            JobDoneEvent(
                ts=self._clock(),
                payload=JobDonePayload(job_id=job_id, session_id=session_id, capture_id=capture_id),
            )
        )

    def _fail(self, job_id: str, kind: str, error: str) -> None:
        log.warning("%s job %s failed: %s", kind, job_id, error)
        self._update(job_id, status="failed", error=error)
        self._events.publish(
            JobFailedEvent(ts=self._clock(), payload=JobFailedPayload(job_id=job_id, error=error))
        )
