"""Background jobs, one at a time (the CPU is the bottleneck), progress as events.

Analyses, and playback copies prepared for older captures (issue #42). The rider can pause or
stop one (issue #58): it obeys between two frames, when it reports its progress.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable, Iterable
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
from openbikefit.domain.entities import View
from openbikefit.domain.errors import (
    CancelledByRiderError,
    ConflictError,
    DomainError,
    NotFoundError,
    StoppedError,
    UnavailableError,
)

log = logging.getLogger(__name__)

Status = Literal["queued", "running", "paused", "done", "failed", "cancelled"]
Kind = Literal["analysis", "playback"]
Source = Literal["live", "file"]
ACTIVE: tuple[Status, ...] = ("queued", "running", "paused")
PROGRESS_MIN_STEP = 0.01
DROP_TIMEOUT_S = 10.0
DROP_POLL_S = 0.02

Progress = Callable[[float], None]
Work = Callable[[Progress], tuple[str, str]]  # → (session id, capture id)


@dataclass(frozen=True, slots=True)
class Job:
    id: str
    status: Status
    kind: Kind = "analysis"
    source: Source | None = None  # what an analysis reads
    name: str | None = None  # name of an imported file
    view: View | None = None
    bike_id: str | None = None
    progress: float = 0.0
    error: str | None = None
    session_id: str | None = None
    capture_id: str | None = None


def _copy_job(capture_id: str) -> Job:
    return Job(id=uuid.uuid4().hex, status="queued", kind="playback", capture_id=capture_id)


class JobControl:
    """The rider's hand on a job, from another thread."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._paused = False
        self._stop: StoppedError | None = None

    def checkpoint(self) -> None:
        """Waits while paused; raises once stopped."""
        with self._changed:
            while self._paused and self._stop is None:
                self._changed.wait()
            if self._stop is not None:
                raise self._stop

    def set_paused(self, paused: bool) -> None:
        with self._changed:
            self._paused = paused
            self._changed.notify_all()

    def stop(self, reason: StoppedError) -> None:
        with self._changed:
            self._stop = self._stop or reason
            self._changed.notify_all()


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
        self._jobs: dict[str, Job] = {}  # in submission order
        self._controls: dict[str, JobControl] = {}  # of the active jobs
        self._discards: dict[str, Callable[[], None]] = {}  # what a job leaves if never started
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="obf-job")

    def submit(self, request: AnalyzeVideoRequest) -> Job:
        def work(progress: Progress) -> tuple[str, str]:
            response = self._analyze().execute(request, progress)
            # The report is ready: the video to replay follows as a job of its own (#64),
            # queued before this one ends so that the interface sees no gap.
            if self._prepare is not None and request.keep_video and request.intrinsics is None:
                self._queue_copy(response.capture_id, request.timestamps)
            return response.session_id, response.capture_id

        live = request.delete_source  # a live recording: its file is ours to remove

        def discard() -> None:
            if live:
                request.video_path.unlink(missing_ok=True)

        job = Job(
            id=uuid.uuid4().hex,
            status="queued",
            source="live" if live else "file",
            name=None if live else request.video_path.name,
            view=request.view,
            bike_id=request.bike_id,
        )
        return self._queue(job, work, discard)

    def submit_playback(self, capture_id: str) -> Job:
        """Prepare the playback copy of a capture; refused at once if it cannot have one."""
        if self._prepare is None:
            raise UnavailableError("playback copies are not available in this engine")
        prepare = self._prepare
        running = self._active_copy(capture_id)
        if running is not None:
            return running
        prepare().check(capture_id)

        def work(progress: Progress) -> tuple[str, str]:
            capture = prepare().execute(capture_id, progress)
            return capture.session_id, capture.id

        return self._queue(_copy_job(capture_id), work)

    def _queue_copy(self, capture_id: str, timestamps: tuple[float, ...] | None) -> None:
        prepare = self._prepare
        assert prepare is not None

        def work(progress: Progress) -> tuple[str, str]:
            capture = prepare().after_analysis(capture_id, timestamps, progress)
            return capture.session_id, capture.id

        self._queue(_copy_job(capture_id), work)

    def _active_copy(self, capture_id: str) -> Job | None:
        return next(
            (j for j in self.active() if j.kind == "playback" and j.capture_id == capture_id), None
        )

    def drop_copies(self, capture_ids: Iterable[str]) -> None:
        """Ends the copies being made of these captures, before their videos are deleted."""
        for capture_id in capture_ids:
            job = self._active_copy(capture_id)
            if job is None:
                continue
            self.cancel(job.id)
            deadline = time.monotonic() + DROP_TIMEOUT_S
            while self._active_copy(capture_id) is not None and time.monotonic() < deadline:
                time.sleep(DROP_POLL_S)  # the file is in use until the current frame is done

    def _queue(self, job: Job, work: Work, discard: Callable[[], None] | None = None) -> Job:
        control = JobControl()
        with self._lock:
            self._jobs[job.id] = job
            self._controls[job.id] = control
            if discard is not None:
                self._discards[job.id] = discard
        self._pool.submit(self._run, job.id, work, job.kind, control)
        return job

    def active(self) -> list[Job]:
        """Jobs not finished, the one being worked on first."""
        with self._lock:
            return [j for j in self._jobs.values() if j.status in ACTIVE]

    def pause(self, job_id: str) -> Job:
        """The job stops after the current frame and keeps its place; the next ones wait."""
        return self._set_paused(job_id, True)

    def resume(self, job_id: str) -> Job:
        return self._set_paused(job_id, False)

    def _set_paused(self, job_id: str, paused: bool) -> Job:
        expected, status = ("running", "paused") if paused else ("paused", "running")
        self.get(job_id)
        with self._lock:
            job = self._jobs[job_id]
            if job.status == status:
                return job  # clicked twice
            if job.status != expected:
                raise ConflictError(f"job {job_id} is {job.status}")
            job = self._jobs[job_id] = replace(job, status=status)
            self._controls[job_id].set_paused(paused)
        log.info("%s job %s %s", job.kind, job_id, "paused" if paused else "resumed")
        return job

    def cancel(self, job_id: str) -> Job:
        """A waiting job is dropped at once; a running one ends after the current frame."""
        self.get(job_id)
        with self._lock:
            job = self._jobs[job_id]
            if job.status not in ACTIVE:
                return job  # finished meanwhile
            self._controls[job_id].stop(CancelledByRiderError("stopped by the rider"))
            if job.status != "queued":
                return job
            job = self._jobs[job_id] = replace(job, status="cancelled")
            discard = self._discards.get(job_id)
        if discard is not None:
            discard()
        log.info("%s job %s cancelled before it started", job.kind, job_id)
        return job

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise NotFoundError(f"job {job_id} not found")
        return job

    def shutdown(self) -> None:
        """Ends the current job: a paused one would keep the engine alive for ever. The
        rider did not ask to drop it, so its video stays."""
        with self._lock:
            for control in self._controls.values():
                control.stop(StoppedError("the engine is closing"))
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _update(self, job_id: str, **changes: object) -> Job:
        with self._lock:
            job = replace(self._jobs[job_id], **changes)  # type: ignore[arg-type]
            self._jobs[job_id] = job
            return job

    def _run(self, job_id: str, work: Work, kind: str, control: JobControl) -> None:
        with self._lock:
            if self._jobs[job_id].status != "queued":  # cancelled while waiting
                del self._controls[job_id]
                return
            self._jobs[job_id] = replace(self._jobs[job_id], status="running")
        try:
            self._work(job_id, work, kind, control)
        finally:
            with self._lock:
                del self._controls[job_id]

    def _work(self, job_id: str, work: Work, kind: str, control: JobControl) -> None:
        last = [0.0]

        def progress(p: float) -> None:
            if p < 1.0:  # at 1 the result is stored: too late to stop
                control.checkpoint()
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
        except CancelledByRiderError:
            log.info("%s job %s cancelled", kind, job_id)
            self._update(job_id, status="cancelled")
            return
        except StoppedError as e:  # the engine is closing: nobody is left to tell
            log.warning("%s job %s ended: %s", kind, job_id, e)
            self._update(job_id, status="failed", error=str(e))
            return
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
