import type { EngineInfo } from "./engine";
import type {
  AccelerationOut,
  AgentOut,
  AdviceOut,
  AnalysisOut,
  AnglesOut,
  AnalyzeRequest,
  BikeHistoryOut,
  BikeOut,
  JobOut,
  LiveStartRequest,
  LiveRecordRequest,
  LiveStatusOut,
  ModelOut,
  PairingOut,
  PlaybackOut,
  Problem,
  ProfileOut,
  ReanalyzeRequest,
  ScaleOut,
  ScaleRequest,
  SessionExport,
  SettingOut,
  SessionDetailOut,
  SessionListItem,
  StorageOut,
  SymptomReportIO,
  TrackOut,
  VersionInfo,
  VideoTicket,
} from "./types";

/** An error answered by the engine as application/problem+json. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(problem: Problem) {
    super(problem.detail ?? problem.title);
    this.name = "ApiError";
    this.status = problem.status;
    this.code = problem.code;
  }
}

type Fetch = typeof fetch;

/** A still frame of a video, in source pixels (the overlay and calibration work in them). */
export interface StillFrame {
  blob: Blob;
  width: number;
  height: number;
  timeS: number;
  durationS: number | null;
}

function headerNumber(response: Response, name: string): number | null {
  const value = Number(response.headers.get(name));
  return response.headers.has(name) && Number.isFinite(value) ? value : null;
}

export class EngineClient {
  constructor(
    readonly info: EngineInfo,
    private readonly fetchImpl: Fetch = (...args) => fetch(...args),
  ) {}

  private async send(method: string, path: string, body?: unknown): Promise<Response> {
    const headers: Record<string, string> = { Authorization: `Bearer ${this.info.secret}` };
    const init: RequestInit = { method, headers };
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body);
    }
    const response = await this.fetchImpl(`${this.info.baseUrl}${path}`, init);
    if (!response.ok) {
      throw new ApiError(await toProblem(response));
    }
    return response;
  }

  private async request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const response = await this.send(method, path, body);
    if (response.status === 204) {
      return undefined as T;
    }
    return (await response.json()) as T;
  }

  version = () => this.request<VersionInfo>("GET", "/version");
  models = () => this.request<ModelOut[]>("GET", "/models");
  installModel = (id: string) =>
    this.request<undefined>("POST", `/models/${enc(id)}/install`);
  profiles = () => this.request<ProfileOut[]>("GET", "/profiles");
  sessions = () => this.request<SessionListItem[]>("GET", "/sessions");
  angles = (captureId: string) =>
    this.request<AnglesOut>("GET", `/captures/${enc(captureId)}/angles`);
  session = (id: string) => this.request<SessionDetailOut>("GET", `/sessions/${enc(id)}`);
  deleteSession = (id: string) => this.request<undefined>("DELETE", `/sessions/${enc(id)}`);
  track = (id: string) => this.request<TrackOut>("GET", `/tracks/${enc(id)}`);
  analyze = (body: AnalyzeRequest) => this.request<JobOut>("POST", "/analyses", body);
  job = (id: string) => this.request<JobOut>("GET", `/jobs/${enc(id)}`);
  /** Jobs running, paused or waiting, the current one first (issue #58). */
  jobs = () => this.request<JobOut[]>("GET", "/jobs");
  pauseJob = (id: string) => this.request<JobOut>("POST", `/jobs/${enc(id)}/pause`);
  resumeJob = (id: string) => this.request<JobOut>("POST", `/jobs/${enc(id)}/resume`);
  cancelJob = (id: string) => this.request<JobOut>("POST", `/jobs/${enc(id)}/cancel`);
  storage = () => this.request<StorageOut>("GET", "/storage");
  agent = () => this.request<AgentOut>("GET", "/agent");
  /** Where inference runs, and whether the analysis fell back to the CPU (issue #47). */
  acceleration = () => this.request<AccelerationOut>("GET", "/acceleration");
  /** After a GPU failure: start the next analysis on the GPU again. */
  retryGpu = () => this.request<AccelerationOut>("POST", "/acceleration/retry");
  /** Frame rate and source time of each frame of a capture's playback copy (issue #42). */
  playback = (captureId: string) =>
    this.request<PlaybackOut>("GET", `/captures/${enc(captureId)}/playback`);
  /** Make the playback copy of a capture analysed before it existed (a background job). */
  preparePlayback = (captureId: string) =>
    this.request<JobOut>("POST", `/captures/${enc(captureId)}/playback`);
  deleteVideo = (captureId: string) =>
    this.request<undefined>("DELETE", `/captures/${enc(captureId)}/video`);
  reanalyze = (captureId: string, body: ReanalyzeRequest) =>
    this.request<AnalysisOut>("POST", `/captures/${enc(captureId)}/reanalyze`, body);
  exportSession = (id: string) =>
    this.request<SessionExport>("GET", `/sessions/${enc(id)}/export`);
  symptoms = (id: string) =>
    this.request<SymptomReportIO>("GET", `/sessions/${enc(id)}/symptoms`);
  saveSymptoms = (id: string, body: SymptomReportIO) =>
    this.request<undefined>("PUT", `/sessions/${enc(id)}/symptoms`, body);
  advice = (id: string, profileId: string) =>
    this.request<AdviceOut>(
      "GET",
      `/sessions/${enc(id)}/advice?profile_id=${enc(profileId)}`,
    );
  calibrate = (body: ScaleRequest) => this.request<ScaleOut>("POST", "/calibration/scale", body);
  bikeSettings = () => this.request<SettingOut[]>("GET", "/bike-settings");
  bikes = () => this.request<BikeOut[]>("GET", "/bikes");
  createBike = (name: string) => this.request<BikeOut>("POST", "/bikes", { name });
  renameBike = (id: string, name: string) =>
    this.request<undefined>("POST", `/bikes/${enc(id)}/name`, { name });
  /** The bike alone (its analyses stay, without a bike), or with its analyses (issue #70). */
  deleteBike = (id: string, withAnalyses: boolean) =>
    this.request<undefined>("DELETE", `/bikes/${enc(id)}${withAnalyses ? "?analyses=true" : ""}`);
  /** The bike's analyses, oldest first, each compared with the previous one (issue #41). */
  bikeAnalyses = (bikeId: string) =>
    this.request<BikeHistoryOut>("GET", `/bikes/${enc(bikeId)}/analyses`);
  /** Rename an analysis; null (or blank) brings the default title back. */
  setSessionTitle = (id: string, title: string | null) =>
    this.request<undefined>("PUT", `/sessions/${enc(id)}/title`, { title });
  /** Attach an analysis to a bike, move it, or (null) detach it. */
  setSessionBike = (id: string, bikeId: string | null) =>
    this.request<undefined>("PUT", `/sessions/${enc(id)}/bike`, { bike_id: bikeId });
  /** The bike settings during an analysis (mm, deg). */
  setSessionSettings = (id: string, settings: Record<string, number>) =>
    this.request<undefined>("PUT", `/sessions/${enc(id)}/settings`, { settings });

  /** A frame of a video file on this computer (before analysis). */
  videoFrame = (videoPath: string, timeS: number) =>
    this.frame(this.send("POST", "/videos/frame", { video_path: videoPath, t_s: timeS }));

  /** A frame of a capture's stored video. */
  captureFrame = (captureId: string, timeS: number) =>
    this.frame(this.send("GET", `/captures/${enc(captureId)}/frame?t_s=${timeS}`));

  private async frame(pending: Promise<Response>): Promise<StillFrame> {
    const response = await pending;
    return {
      blob: await response.blob(),
      width: headerNumber(response, "X-Frame-Width") ?? 0,
      height: headerNumber(response, "X-Frame-Height") ?? 0,
      timeS: headerNumber(response, "X-Frame-Time") ?? 0,
      durationS: headerNumber(response, "X-Video-Duration"),
    };
  }

  pairingStatus = () => this.request<PairingOut>("GET", "/pairing");
  pairingStart = () => this.request<PairingOut>("POST", "/pairing");
  pairingStop = () => this.request<PairingOut>("DELETE", "/pairing");

  liveStart = (body: LiveStartRequest) => this.request<LiveStatusOut>("POST", "/live/start", body);
  liveStop = () => this.request<LiveStatusOut>("POST", "/live/stop");
  liveStatus = () => this.request<LiveStatusOut>("GET", "/live");
  liveRecord = (body: LiveRecordRequest) =>
    this.request<LiveStatusOut>("POST", "/live/record", body);
  liveRecordStop = () => this.request<LiveStatusOut>("POST", "/live/record/stop");
  liveRecordCancel = () => this.request<LiveStatusOut>("DELETE", "/live/record");

  /** Absolute URL of a capture's video, valid for a few minutes (no secret in it). */
  async videoUrl(captureId: string): Promise<string> {
    const ticket = await this.request<VideoTicket>(
      "POST",
      `/captures/${enc(captureId)}/video-ticket`,
    );
    return `${this.info.baseUrl}${ticket.url}`;
  }
}

const enc = encodeURIComponent;

async function toProblem(response: Response): Promise<Problem> {
  try {
    const body = (await response.json()) as Partial<Problem>;
    if (typeof body.title === "string" && typeof body.code === "string") {
      return { type: "about:blank", status: response.status, ...body } as Problem;
    }
  } catch {
    // not JSON: fall through
  }
  return {
    type: "about:blank",
    title: response.statusText || "Request failed",
    status: response.status,
    code: "http_error",
    detail: null,
  };
}
