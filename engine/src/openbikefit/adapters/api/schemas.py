"""Pydantic schemas: the single source of the API contracts (ARCHITECTURE.md §11).

TypeScript types are generated from them (``just gen-contracts``): REST via ``openapi.json``,
WebSocket messages via the JSON Schema of :data:`EventMessage`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

ENVELOPE_VERSION = 1


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- system ----------------------------------------------------------------------------------


class Health(Model):
    status: Literal["ok"] = "ok"


class VersionInfo(Model):
    engine: str
    protocol: int
    algorithm: str
    python: str
    onnxruntime: str
    providers: list[str]


class Problem(Model):
    """RFC 9457 problem details (``application/problem+json``)."""

    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None
    code: str


# --- catalogue -------------------------------------------------------------------------------


class ModelOut(Model):
    id: str
    runtime: str
    installed: bool
    heel_toe: bool
    weights_license: str
    download_bytes: int
    training_data_caveat: str | None
    supported: bool


class RangeOut(Model):
    low: float
    high: float
    unit: str
    sources: list[str]
    note: str


class ProfileOut(Model):
    id: str
    name: str
    description: str
    ranges: dict[str, RangeOut]


# --- analysis --------------------------------------------------------------------------------

Side = Literal["left", "right"]
ViewName = Literal["left", "right", "front", "rear"]


class AnalyzeRequest(Model):
    video_path: str = Field(description="Absolute path of a video file on this computer")
    view: ViewName = "left"
    profile_id: str = "road-endurance"
    side: Side | None = None
    mm_per_px: float | None = Field(default=None, gt=0)
    keep_video: bool = True
    session_id: str | None = None


class JobOut(Model):
    id: str
    status: Literal["queued", "running", "done", "failed"]
    progress: float
    error: str | None = None
    session_id: str | None = None
    capture_id: str | None = None


class MetricOut(Model):
    name: str
    unit: str
    median: float | None
    sd: float | None
    n: int
    values: list[float | None]


class QualityOut(Model):
    score: float | None
    level: Literal["high", "medium", "low"]
    components: dict[str, float | None]
    issues: list[str]
    can_recommend: bool


class FindingOut(Model):
    metric: str
    value: float | None
    low: float
    high: float
    verdict: Literal["below", "in_range", "above", "unknown"]
    distance_to_edge: float | None


class RecommendationOut(Model):
    kind: Literal["saddle_height"]
    change_mm: float | None
    direction: int
    current_value: float | None
    target_value: float | None
    rationale: str


class AnalysisOut(Model):
    algorithm_version: str
    side: Side
    frames: int
    duration_s: float | None
    fps: float | None
    strokes: int
    cadence_rpm: float | None
    bdc_indices: list[int]
    metrics: dict[str, MetricOut]
    quality: QualityOut
    findings: list[FindingOut]
    recommendations: list[RecommendationOut]
    thigh_px: float | None
    shin_px: float | None
    knee_jitter_deg: float | None


class CameraOut(Model):
    device: str
    width: int
    height: int
    fps: float
    mm_per_px: float | None


class CaptureOut(Model):
    id: str
    view: ViewName
    created_at: datetime
    camera: CameraOut
    has_video: bool
    track_id: str | None
    analysis: AnalysisOut | None


class SessionSummary(Model):
    id: str
    created_at: datetime
    note: str
    revision_id: str | None


class SessionDetailOut(Model):
    session: SessionSummary
    captures: list[CaptureOut]


class TrackOut(Model):
    """Keypoints per frame: ``points[frame][keypoint] = [x, y, confidence]``."""

    ts: list[float]
    points: list[list[list[float | None]]]
    keypoints: list[str]


class VideoTicket(Model):
    url: str
    expires_in_s: int


class StorageOut(Model):
    videos_bytes: int


# --- live ------------------------------------------------------------------------------------


class LiveStartRequest(Model):
    source: str = Field(default="webcam:0", description="'webcam:<index>' or 'synthetic'")
    side: Side | None = None


class LiveStatusOut(Model):
    running: bool
    source: str | None
    captured: int
    processed: int
    dropped: int
    errors: int


# --- WebSocket events (reliable channel) -----------------------------------------------------


class JobProgressPayload(Model):
    job_id: str
    progress: float


class JobProgressEvent(Model):
    v: Literal[1] = 1
    type: Literal["job.progress"] = "job.progress"
    ts: float
    payload: JobProgressPayload


class JobDonePayload(Model):
    job_id: str
    session_id: str
    capture_id: str


class JobDoneEvent(Model):
    v: Literal[1] = 1
    type: Literal["job.done"] = "job.done"
    ts: float
    payload: JobDonePayload


class JobFailedPayload(Model):
    job_id: str
    error: str


class JobFailedEvent(Model):
    v: Literal[1] = 1
    type: Literal["job.failed"] = "job.failed"
    ts: float
    payload: JobFailedPayload


class LiveAnglesPayload(Model):
    frame_id: int
    ts_source: float
    side: Side | None
    angles: dict[str, float | None]
    latency_ms: float


class LiveAnglesEvent(Model):
    v: Literal[1] = 1
    type: Literal["live.angles"] = "live.angles"
    ts: float
    payload: LiveAnglesPayload


class LiveStatusEvent(Model):
    v: Literal[1] = 1
    type: Literal["live.status"] = "live.status"
    ts: float
    payload: LiveStatusOut


EventMessage = Annotated[
    JobProgressEvent | JobDoneEvent | JobFailedEvent | LiveAnglesEvent | LiveStatusEvent,
    Field(discriminator="type"),
]


class PreviewHeader(Model):
    """JSON header of a binary preview message: ``uint32 LE length | header | JPEG``."""

    v: Literal[1] = 1
    frame_id: int
    ts_source: float
    width: int
    height: int
    jpeg_width: int
    jpeg_height: int
    side: Side | None
    points: list[list[float | None]] | None
