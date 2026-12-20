import type { EngineInfo } from "./engine";
import type {
  AnalyzeRequest,
  JobOut,
  LiveStartRequest,
  LiveStatusOut,
  ModelOut,
  Problem,
  ProfileOut,
  SessionDetailOut,
  SessionSummary,
  StorageOut,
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

export class EngineClient {
  constructor(
    readonly info: EngineInfo,
    private readonly fetchImpl: Fetch = (...args) => fetch(...args),
  ) {}

  private async request<T>(method: string, path: string, body?: unknown): Promise<T> {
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
    if (response.status === 204) {
      return undefined as T;
    }
    return (await response.json()) as T;
  }

  version = () => this.request<VersionInfo>("GET", "/version");
  models = () => this.request<ModelOut[]>("GET", "/models");
  profiles = () => this.request<ProfileOut[]>("GET", "/profiles");
  sessions = () => this.request<SessionSummary[]>("GET", "/sessions");
  session = (id: string) => this.request<SessionDetailOut>("GET", `/sessions/${enc(id)}`);
  deleteSession = (id: string) => this.request<undefined>("DELETE", `/sessions/${enc(id)}`);
  track = (id: string) => this.request<TrackOut>("GET", `/tracks/${enc(id)}`);
  analyze = (body: AnalyzeRequest) => this.request<JobOut>("POST", "/analyses", body);
  job = (id: string) => this.request<JobOut>("GET", `/jobs/${enc(id)}`);
  storage = () => this.request<StorageOut>("GET", "/storage");
  deleteVideo = (captureId: string) =>
    this.request<undefined>("DELETE", `/captures/${enc(captureId)}/video`);
  liveStart = (body: LiveStartRequest) => this.request<LiveStatusOut>("POST", "/live/start", body);
  liveStop = () => this.request<LiveStatusOut>("POST", "/live/stop");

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
