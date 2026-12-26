"""Ports (ARCHITECTURE.md §5). Each has at least two implementations, or a fake for the tests."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

import numpy as np
from numpy.typing import NDArray

from openbikefit.domain.camera import CameraSetup
from openbikefit.domain.crop import Box
from openbikefit.domain.entities import (
    AnalysisRecord,
    Bike,
    Capture,
    KeypointTrackRef,
    Playback,
    Session,
    TrackKey,
    Video,
    View,
)
from openbikefit.domain.kinematics import Track
from openbikefit.domain.skeleton import Pose, SkeletonCapabilities
from openbikefit.domain.symptoms import SymptomReport


@dataclass(frozen=True, slots=True)
class Frame:
    image: NDArray[np.uint8]  # H×W×3, BGR
    ts_source: float  # seconds, clock of the source (RTP, file timestamp, camera)
    ts_arrival: float  # seconds, monotonic clock of the engine
    source_id: str
    frame_id: int
    # Direction opposite gravity in this image's pixel axes (y down), from the camera's motion
    # sensor when it has one (phone). Gives the true vertical: see domain.orientation.
    up: tuple[float, float] | None = None

    @property
    def height(self) -> int:
        return int(self.image.shape[0])

    @property
    def width(self) -> int:
        return int(self.image.shape[1])


@dataclass(frozen=True, slots=True)
class SourceInfo:
    width: int
    height: int
    fps: float  # nominal; kinematics never relies on it
    frame_count: int | None  # None for live sources
    device: str


class FrameSource(Protocol):
    @property
    def info(self) -> SourceInfo: ...

    def frames(self) -> Iterator[Frame]:
        """Pull frames until the end of the stream."""
        ...

    def close(self) -> None: ...


class FrameRecorder(Protocol):
    """Writes the frames of a recording to a video file (live mode, issue #19)."""

    @property
    def path(self) -> Path: ...

    def write(self, frame: Frame) -> bool:
        """False when the frame was left out (it then has no timestamp in the recording)."""
        ...

    def close(self) -> None: ...


@dataclass(frozen=True, slots=True)
class PlaybackFormat:
    """Size (even numbers of pixels) and constant frame rate of a playback copy."""

    width: int
    height: int
    fps: float


class PlaybackEncoder(Protocol):
    """Writes the playback copy of a video (issue #42): frames warped by an affine map."""

    def write(self, image: NDArray[np.uint8], matrix: NDArray[np.float64]) -> None:
        """Add ``image`` (BGR, stored size) warped by the 2×3 ``matrix`` as the next frame."""
        ...

    def finish(self) -> Path:
        """Close the file and return it: a temporary file the caller imports and removes."""
        ...

    def abort(self) -> None:
        """Stop and remove the partial file."""
        ...


@dataclass(frozen=True, slots=True)
class ProcessorInfo:
    model_id: str
    model_sha256: str
    provider: str  # execution provider actually used
    precision: str  # "fp32", "fp16"


class AcceleratorLostError(Exception):
    """The accelerator (GPU) a processor runs on failed: device removed, reset, out of memory.

    ``PoseFrameProcessor.process`` raises it only for a non-CPU device. The processor is then
    unusable; the caller may start the work again from the beginning on another processor.
    """

    def __init__(self, provider: str, reason: str) -> None:
        super().__init__(f"accelerator {provider} failed: {reason}")
        self.provider = provider
        self.reason = reason


class PoseFrameProcessor(Protocol):
    """Detection, tracking and cropping are internal: one-stage and top-down models fit alike.

    ``process`` may raise ``AcceleratorLostError`` when it runs on a GPU that fails.
    """

    @property
    def capabilities(self) -> SkeletonCapabilities: ...

    @property
    def info(self) -> ProcessorInfo: ...

    def process(self, frame: Frame) -> Pose | None: ...

    def reset(self) -> None:
        """Forget tracking state before a new, unrelated stream."""
        ...


@runtime_checkable
class RiderLocator(Protocol):
    """A top-down processor whose two halves can run apart: find the rider, then the pose.

    Lets an analysis detect on a few frames only (issue #64). One-stage models do not have it.
    Both may raise ``AcceleratorLostError`` and leave the tracking state alone.
    """

    def locate(self, image: NDArray[np.uint8]) -> Box | None: ...

    def pose_in(self, frame: Frame, box: Box) -> Pose | None: ...


@dataclass(frozen=True, slots=True)
class PairingTicket:
    url: str  # camera page address; the key is in the fragment (never sent to a server)
    room: str
    expires_at: float  # wall clock, seconds


class PairingState(StrEnum):
    IDLE = "idle"
    WAITING = "waiting"  # room open, QR code shown, no phone yet
    CONNECTING = "connecting"  # the phone joined; offer/answer and ICE in progress
    CONNECTED = "connected"  # video flows directly over the local network
    FAILED = "failed"
    EXPIRED = "expired"  # nobody joined before the room expired
    CLOSED = "closed"  # the phone left or the user stopped


class MotionState(StrEnum):
    """The phone's accelerometer vertical, once the phone is connected (issue #46)."""

    PENDING = "pending"  # just connected, no reading yet
    OK = "ok"  # readings arrive; the roll is known
    MISSING = "missing"  # nothing after the grace period: refused, unavailable or an old page


@dataclass(frozen=True, slots=True)
class PairingStatus:
    state: PairingState
    ticket: PairingTicket | None = None
    error: str | None = None
    width: int | None = None  # of the received video, once connected
    height: int | None = None
    fps: float | None = None  # frames per second received from the phone, last 2 s
    motion: MotionState | None = None  # the phone's vertical; None unless connected
    roll_deg: float | None = None  # camera roll measured by the phone, degrees


class PairingService(Protocol):
    """One phone at a time (ARCHITECTURE.md §12)."""

    def start(self) -> PairingStatus:
        """Open a new room and wait for the phone.

        A phone already connected or connecting is kept and its status returned, ticket not
        refreshed: call stop() first to pair another one. A room still waiting is replaced.
        """
        ...

    def status(self) -> PairingStatus: ...

    def source(self) -> FrameSource:
        """Frames of the connected phone; raises PhoneNotConnectedError when there is none.

        Closing the source leaves the phone connected, ready for the next live session.
        """
        ...

    def stop(self) -> PairingStatus:
        """Hang up (the user's choice: state CLOSED, no error)."""
        ...

    def close(self) -> None:
        """Release everything at engine shutdown."""
        ...


class SessionRepository(Protocol):
    def add_session(self, session: Session) -> None: ...

    def get_session(self, session_id: str) -> Session: ...

    def list_sessions(self) -> Sequence[Session]: ...

    def delete_session(self, session_id: str) -> None: ...

    def update_session(self, session: Session) -> None:
        """Bike, title, settings and note; NotFoundError for an unknown session."""
        ...

    def list_sessions_for_bike(self, bike_id: str) -> Sequence[Session]:
        """Oldest first."""
        ...

    def set_symptoms(self, session_id: str, report: SymptomReport) -> None: ...

    def get_symptoms(self, session_id: str) -> SymptomReport | None: ...

    def add_bike(self, bike: Bike) -> None: ...

    def get_bike(self, bike_id: str) -> Bike: ...

    def list_bikes(self) -> Sequence[Bike]: ...

    def rename_bike(self, bike_id: str, name: str) -> None: ...

    def delete_bike(self, bike_id: str) -> None: ...

    def set_capture_camera(self, capture_id: str, camera: CameraSetup) -> None: ...

    def set_capture_view(self, capture_id: str, view: View) -> None: ...

    def add_capture(self, capture: Capture) -> None: ...

    def get_capture(self, capture_id: str) -> Capture: ...

    def list_captures(self, session_id: str) -> Sequence[Capture]: ...

    def set_capture_video(self, capture_id: str, video_id: str | None) -> None: ...

    def set_playback(self, capture_id: str, playback: Playback | None) -> None:
        """Record (or with None, forget) the capture's playback copy."""
        ...

    def get_playback(self, capture_id: str) -> Playback | None: ...

    def add_video(self, video: Video) -> None: ...

    def get_video(self, video_id: str) -> Video: ...

    def delete_video(self, video_id: str) -> None: ...

    def add_track(self, track: KeypointTrackRef) -> None: ...

    def find_track(self, key: TrackKey) -> KeypointTrackRef | None: ...

    def list_tracks(self, capture_id: str) -> Sequence[KeypointTrackRef]: ...

    def add_analysis(self, analysis: AnalysisRecord) -> None: ...

    def list_analyses(self, track_id: str) -> Sequence[AnalysisRecord]: ...


class TrackStore(Protocol):
    """Immutable keypoint tracks: writing an existing id is an error."""

    def write(self, track_id: str, track: Track, metadata: dict[str, str]) -> None: ...

    def read(self, track_id: str) -> Track: ...

    def delete(self, track_id: str) -> None: ...


class VideoStore(Protocol):
    def import_file(self, source: Path) -> Video:
        """Copy a video into the store; identical content is stored once (sha256)."""
        ...

    def path(self, video: Video) -> Path: ...

    def delete(self, video: Video) -> None: ...

    def used_bytes(self) -> int: ...
