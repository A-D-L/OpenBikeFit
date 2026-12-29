"""Pydantic schemas: the single source of the API contracts (ARCHITECTURE.md §11).

TypeScript types are generated from them (``just gen-contracts``): REST via ``openapi.json``,
WebSocket messages via the JSON Schema of :data:`EventMessage`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Protocol, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from openbikefit.application.use_cases.live_recording import MAX_START_DELAY_S, START_DELAY_S
from openbikefit.domain.advice import Adjust, Support
from openbikefit.domain.crop import CropMethod
from openbikefit.domain.fit import Area, Basis, Evidence
from openbikefit.domain.symptoms import (
    BodySide,
    RecentChange,
    RedFlag,
    StrokePhase,
    SymptomKind,
    Trigger,
    Zone,
)

ENVELOPE_VERSION = 1


FramingIssueName = Literal[
    "no_rider", "joints_hidden", "rider_too_small", "too_close_to_edge", "camera_not_side_on"
]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- system ----------------------------------------------------------------------------------


class Health(Model):
    status: Literal["ok"] = "ok"


class AgentOut(Model):
    """How an AI agent client launches the MCP server on this computer (docs/AGENT.md)."""

    server: str = Field(description="Name to give the server in the client's configuration")
    command: str
    args: list[str]


class AccelerationOut(Model):
    """Where pose inference runs (ARCHITECTURE.md §13): the live preview and the analysis."""

    mode: Literal["auto", "live", "cpu"] = Field(
        description="OBF_ACCELERATOR: auto, live (GPU for the live preview only) or cpu"
    )
    live: list[str] = Field(description="Providers of the live preview, preferred first")
    analysis: str = Field(description="Provider the next analysis starts on (FP32)")
    degraded: Literal["crash", "lost"] | None = Field(
        default=None,
        description="Why the analysis is on the CPU although a GPU was chosen: the engine "
        "stopped during a GPU run (crash), or the GPU failed during one (lost)",
    )
    crashed_provider: str | None = None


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
    default: bool = False  # the model the engine uses
    installing: bool = False
    install_progress: float | None = None  # 0-1 while installing, when the size is known
    install_error: str | None = None  # why the last installation failed


class RangeOut(Model):
    low: float
    high: float
    unit: str
    sources: list[str]
    note: str


class ApproachOut(Model):
    """The school of thought behind a profile (docs/BIKEFITTING.md §2)."""

    school: str
    philosophy: str
    evidence: Evidence = Field(description="S study, CR clinical review, PL practitioner lore")
    basis: Basis
    static_offset_deg: float
    order: list[Area] = Field(description="Order in which this approach adjusts areas")
    needs: list[str] = Field(description="Views or data beyond the side video")


class ProfileOut(Model):
    id: str
    name: str
    description: str
    ranges: dict[str, RangeOut]
    approach: ApproachOut | None = None


# --- symptoms and complete advice ------------------------------------------------------------


class SymptomIO(Model):
    zone: Zone
    side: BodySide = BodySide.BOTH
    kind: SymptomKind = SymptomKind.PAIN
    intensity: int = Field(default=3, ge=0, le=10, description="0-10 while riding")
    onset_minutes: int | None = Field(default=None, ge=0)
    triggers: list[Trigger] = Field(default_factory=list[Trigger])
    phase: StrokePhase = StrokePhase.UNKNOWN
    weeks: float | None = Field(default=None, ge=0, description="How long it has lasted")


class SymptomReportIO(Model):
    symptoms: list[SymptomIO] = Field(default_factory=list[SymptomIO], max_length=20)
    red_flags: list[RedFlag] = Field(default_factory=list[RedFlag])
    recent_changes: list[RecentChange] = Field(default_factory=list[RecentChange])
    no_improvement_after_changes: bool = False
    note: str = Field(default="", max_length=2000)


class HypothesisOut(Model):
    symptom: int = Field(description="Index in the report's symptoms")
    cause: str
    support: Support
    evidence: Evidence
    adjusts: list[Adjust]
    likely: bool = Field(description="A trigger or a recent change points to this cause")
    needs_view: str | None


class PlanStepOut(Model):
    adjust: Adjust
    area: Area
    step: float
    unit: str
    because: list[str]
    symptoms: list[int]
    measured: bool = Field(description="Backed by the measurement, not only by the symptom")
    likely: bool = Field(description="The rider's answers point to it")
    now: bool = Field(description="The one change to make first")


class MeasurementOut(Model):
    reliable: bool
    metrics: dict[str, float]
    saddle_change_mm: float | None


class AdviceOut(Model):
    session_id: str
    profile_id: str
    referral: bool = Field(description="Red flag: no position advice, see a health professional")
    consult: bool = Field(description="See a professional alongside the advice")
    measured: bool
    missing_views: list[str]
    report: SymptomReportIO
    measurements: dict[str, MeasurementOut]
    hypotheses: list[HypothesisOut]
    plan: list[PlanStepOut]


# --- analysis --------------------------------------------------------------------------------

Side = Literal["left", "right"]
ViewName = Literal["left", "right", "front", "rear"]
# "auto": a side view, left or right found on the rider.
ViewChoice = Literal["auto", "left", "right", "front", "rear"]


BIKE_ID_HELP = "The new analysis is added to this bike (not with session_id)"
SETTINGS_HELP = (
    "Bike settings during the new analysis (mm, deg); omitted: those of the bike's previous"
    " analysis (not with session_id)"
)


class _NewSession(Protocol):
    session_id: str | None
    bike_id: str | None
    settings: dict[str, float] | None


def _new_session_only[M: _NewSession](m: M) -> M:
    """A bike and settings describe a new analysis: adding a view keeps the session's own."""
    if m.session_id is not None and (m.bike_id is not None or m.settings is not None):
        raise ValueError("bike_id and settings apply to a new analysis, not with session_id")
    return m


class AnalyzeRequest(Model):
    video_path: str = Field(description="Absolute path of a video file on this computer")
    view: ViewChoice = "auto"
    profile_id: str = "road-endurance"
    side: Side | None = None
    mm_per_px: float | None = Field(default=None, gt=0)
    keep_video: bool = True
    session_id: str | None = Field(default=None, description="Add a view to this session")
    bike_id: str | None = Field(default=None, description=BIKE_ID_HELP)
    settings: dict[str, float] | None = Field(default=None, description=SETTINGS_HELP)

    @model_validator(mode="after")
    def check_new_session(self) -> Self:
        return _new_session_only(self)


class ReanalyzeRequest(Model):
    """Omit a field to keep its current value; ``mm_per_px: null`` removes the scale."""

    profile_id: str | None = None
    mm_per_px: float | None = Field(default=None, gt=0)
    side: Side | None = None


class FrameRequest(Model):
    video_path: str = Field(description="Absolute path of a video file on this computer")
    t_s: float = Field(default=0.0, ge=0)


Point = tuple[float, float]


class ScaleRequest(Model):
    """Two ends of an object of known length, in source pixels (issue #13)."""

    a: Point
    b: Point
    length_mm: float = Field(gt=0)
    object_distance_mm: float | None = Field(default=None, gt=0)
    bike_plane_distance_mm: float | None = Field(default=None, gt=0)


class ScaleOut(Model):
    mm_per_px: float
    length_px: float


class JobOut(Model):
    id: str
    status: Literal["queued", "running", "paused", "done", "failed", "cancelled"]
    progress: float
    kind: Literal["analysis", "playback"]
    source: Literal["live", "file"] | None = None  # what an analysis reads
    name: str | None = None  # name of an imported file
    view: ViewName | None = None
    bike_id: str | None = None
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
    # A copy of the video, upright like the keypoints, that the interface can replay (#42).
    has_playback: bool
    track_id: str | None
    analysis: AnalysisOut | None
    provenance: ProvenanceOut | None = None
    filmed_side: Side | None = Field(
        default=None, description="Side the video shows (session detail only)"
    )


class SessionSummary(Model):
    """A session: what the interface calls an analysis."""

    id: str
    created_at: datetime
    title: str | None = Field(
        description="None: the interface shows 'Analyse <local date and time>'"
    )
    note: str
    bike_id: str | None
    settings: dict[str, float] = Field(
        description="Bike settings during this analysis (mm, deg), keys from /bike-settings"
    )


class BikeRefOut(Model):
    id: str
    name: str


class ProvenanceOut(Model):
    """What a result was computed from: enough to reproduce it (ARCHITECTURE.md §7)."""

    model_id: str
    model_sha256: str
    provider: str
    precision: str
    crop: CropMethod = Field(description="Where the pose model looked for the rider")
    profile_id: str
    algorithm_version: str
    analysed_at: datetime


class SessionListItem(Model):
    session: SessionSummary
    bike: BikeRefOut | None
    views: list[ViewName]
    side: Side | None = Field(description="Side of the headline analysis (left first)")
    quality_score: float | None
    quality_level: Literal["high", "medium", "low"] | None
    can_recommend: bool
    knee_bdc_flexion: float | None


class AnglesOut(Model):
    """Angles of the filmed side per frame (degrees, null when not measurable)."""

    side: Side
    ts: list[float]
    knee_flexion: list[float | None]
    hip_angle: list[float | None]
    back_angle: list[float | None]
    bdc_indices: list[int]


class DifferenceOut(Model):
    metric: str
    before: float | None
    after: float | None
    change: float | None
    threshold: float | None
    notable: bool
    unit: str = "deg"


class ComparisonOut(Model):
    """Before / after: against the bike's previous analysis of the same side and profile."""

    previous: SessionSummary
    adjustment: dict[str, float] = Field(
        description="Settings changed as recorded (after - before); empty: none noted"
    )
    changes: list[DifferenceOut]


class SessionDetailOut(Model):
    session: SessionSummary
    captures: list[CaptureOut]
    bike: BikeRefOut | None = None
    comparison: ComparisonOut | None = None
    asymmetry: list[DifferenceOut] = Field(
        default_factory=list[DifferenceOut], description="Right minus left, both sides analysed"
    )


class SessionExport(Model):
    """A session as a self-contained JSON document (issue #28)."""

    format: Literal["openbikefit.session"] = "openbikefit.session"
    format_version: Literal[2] = 2
    exported_at: datetime
    engine: VersionInfo
    detail: SessionDetailOut


# --- bikes ------------------------------------------------------------------------------------


class SettingOut(Model):
    key: str
    unit: str


class BikeIn(Model):
    name: str = Field(min_length=1, max_length=80)


class BikeOut(Model):
    id: str
    name: str
    created_at: datetime


class BikeAnalysisOut(SessionListItem):
    comparison: ComparisonOut | None


class BikeHistoryOut(Model):
    bike: BikeOut
    analyses: list[BikeAnalysisOut] = Field(description="Oldest first")


class SessionTitleIn(Model):
    title: str | None = Field(
        max_length=200,  # whitespace is collapsed, then 80 characters at most
        description="Blank or null: back to the default title",
    )


class SessionBikeIn(Model):
    bike_id: str | None = Field(description="null: the analysis keeps no bike")


class SessionSettingsIn(Model):
    settings: dict[str, float] = Field(description="Keys from /bike-settings (mm, deg)")


class TrackOut(Model):
    """Keypoints per frame: ``points[frame][keypoint] = [x, y, confidence]``."""

    ts: list[float]
    points: list[list[list[float | None]]]
    keypoints: list[str]


class PlaybackOut(Model):
    """The capture's playback copy: frame k (shown from k / fps seconds) was taken at ts[k].

    ``ts`` are on the keypoint track's clock: frame k shows the track's row with that time.
    """

    fps: float
    ts: list[float]


class VideoTicket(Model):
    url: str
    expires_in_s: int


class StorageOut(Model):
    videos_bytes: int


# --- live ------------------------------------------------------------------------------------


class PairingOut(Model):
    state: Literal["idle", "waiting", "connecting", "connected", "failed", "expired", "closed"]
    url: str | None = Field(
        default=None, description="Camera page link (the QR code); the key is after '#'"
    )
    expires_at: datetime | None = None
    error: str | None = Field(
        default=None,
        description=(
            "Why the pairing ended or cannot start: relay_unreachable, connection_failed "
            "(network path lost or negotiation failed), phone_disconnected (the phone left), "
            "unavailable (not configured). None after the user's own stop"
        ),
    )
    width: int | None = None
    height: int | None = None
    fps: float | None = Field(
        default=None, description="Frames per second received from the phone (last 2 s)"
    )
    motion: Literal["pending", "ok", "missing"] | None = Field(
        default=None,
        description=(
            "The phone's accelerometer vertical, while connected: pending (just connected), "
            "ok (readings arrive), missing (none after a few seconds: motion sensors refused "
            "or unavailable on the phone, or an old camera page). None unless connected"
        ),
    )
    roll_deg: float | None = Field(
        default=None,
        description=(
            "Camera roll measured by the phone, degrees, 0.1 precision (positive: the camera "
            "leans to the left). A measurement: the analysis may still overrule the phone"
        ),
    )
    qr: list[str] | None = Field(
        default=None,
        description="QR code of the link while waiting: one string of '0'/'1' per row of modules",
    )


class LiveStartRequest(Model):
    source: str = Field(
        default="webcam:0", description="'webcam:<index>', 'phone' (paired) or 'synthetic'"
    )
    side: Side | None = None
    profile_id: str = Field(
        default="road-endurance", description="target ranges of the live summary"
    )


class RecordingOut(Model):
    state: Literal["idle", "countdown", "armed", "recording", "submitted", "failed"]
    auto_start: bool
    duration_s: float
    elapsed_s: float
    delay_s: float  # start delay of the current (or last) request
    starts_in_s: float | None  # seconds left before the start delay ends ('countdown' only)
    frames: int
    cadence_rpm: float | None
    job_id: str | None  # the reference analysis, once submitted
    error: str | None


class LiveRecordRequest(Model):
    """Reference recording from live mode; the analysis options are those of POST /analyses."""

    auto_start: bool = Field(
        default=True, description="wait for a steady cadence (5 s) instead of starting at once"
    )
    duration_s: float = Field(default=30.0, ge=10.0, le=120.0)
    delay_s: float = Field(
        default=START_DELAY_S,
        ge=0.0,
        le=MAX_START_DELAY_S,
        description="time to get on the bike before recording (or waiting for a steady cadence)",
    )
    view: ViewChoice = "auto"
    profile_id: str = "road-endurance"
    side: Side | None = None
    mm_per_px: float | None = Field(default=None, gt=0)
    session_id: str | None = None
    bike_id: str | None = Field(default=None, description=BIKE_ID_HELP)
    settings: dict[str, float] | None = Field(default=None, description=SETTINGS_HELP)
    keep_video: bool = True

    @model_validator(mode="after")
    def check_new_session(self) -> Self:
        return _new_session_only(self)


class LiveStatusOut(Model):
    running: bool
    source: str | None
    captured: int
    processed: int
    dropped: int
    errors: int
    recording: RecordingOut | None = None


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


class LiveMetricOut(Model):
    median: float | None
    sd: float | None


class LiveSummaryPayload(Model):
    """Rolling summary of the last seconds of live mode: indicative, never a recommendation."""

    side: Side
    window_s: float
    strokes: int
    cadence_rpm: float | None
    quality_score: float | None
    quality_level: Literal["high", "medium", "low"]
    metrics: dict[str, LiveMetricOut]
    findings: list[FindingOut]


class LiveSummaryEvent(Model):
    v: Literal[1] = 1
    type: Literal["live.summary"] = "live.summary"
    ts: float
    payload: LiveSummaryPayload


class ModelProgressPayload(Model):
    model_id: str
    progress: float | None  # None when the size is unknown


class ModelProgressEvent(Model):
    v: Literal[1] = 1
    type: Literal["model.progress"] = "model.progress"
    ts: float
    payload: ModelProgressPayload


class ModelDonePayload(Model):
    model_id: str
    error: str | None = None  # set when the installation failed


class ModelDoneEvent(Model):
    v: Literal[1] = 1
    type: Literal["model.done"] = "model.done"
    ts: float
    payload: ModelDonePayload


class LiveStatusEvent(Model):
    v: Literal[1] = 1
    type: Literal["live.status"] = "live.status"
    ts: float
    payload: LiveStatusOut


EventMessage = Annotated[
    JobProgressEvent
    | JobDoneEvent
    | JobFailedEvent
    | LiveAnglesEvent
    | LiveSummaryEvent
    | LiveStatusEvent
    | ModelProgressEvent
    | ModelDoneEvent,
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
    framing: list[FramingIssueName] = Field(
        default_factory=list[FramingIssueName],
        description="Framing assistant: what to fix before recording (empty when well framed)",
    )


SessionDetailOut.model_rebuild()
SessionExport.model_rebuild()
