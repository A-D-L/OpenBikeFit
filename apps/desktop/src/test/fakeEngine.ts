// A fake engine answering over a fake fetch, with fixtures produced by the real engine
// (simulated mode): regenerate them with `just ui-fixtures`.
import { EngineClient } from "../shared/api/client";
import { fromPort } from "../shared/api/engine";
import type {
  AccelerationOut,
  AdviceOut,
  AnglesOut,
  BikeHistoryOut,
  BikeOut,
  ModelOut,
  ProfileOut,
  SessionDetailOut,
  SessionListItem,
  SettingOut,
} from "../shared/api/types";
import angles from "./fixtures/angles.json";
import bikeHistory from "./fixtures/bike-history.json";
import bikeSettings from "./fixtures/bike-settings.json";
import bikes from "./fixtures/bikes.json";
import profiles from "./fixtures/profiles.json";
import session from "./fixtures/session.json";
import sessions from "./fixtures/sessions.json";

export const SESSION = session as unknown as SessionDetailOut;
export const PROFILES = profiles as unknown as ProfileOut[];
export const BIKES = bikes as unknown as BikeOut[];
export const BIKE_HISTORY = bikeHistory as unknown as BikeHistoryOut;
export const BIKE_SETTINGS = bikeSettings as unknown as SettingOut[];
export const SESSIONS = sessions as unknown as SessionListItem[];
export const ANGLES = angles as unknown as AnglesOut;
export const AGENT = {
  server: "openbikefit",
  command: "C:/OpenBikeFit/python.exe",
  args: ["-m", "openbikefit.mcp", "--data-dir", "C:/Users/rider/OpenBikeFit"],
};

const VERSION = {
  engine: "0.1.0",
  protocol: 1,
  algorithm: "1.0.0",
  python: "3.12",
  onnxruntime: "1.20",
  providers: ["CPUExecutionProvider"],
};

export const ACCELERATION: AccelerationOut = {
  mode: "auto",
  live: ["CPUExecutionProvider"],
  analysis: "CPUExecutionProvider",
  degraded: null,
  crashed_provider: null,
};

export const MODEL: ModelOut = {
  id: "rtmpose-m-halpe26",
  runtime: "rtmpose",
  installed: true,
  heel_toe: true,
  weights_license: "Apache-2.0 (OpenMMLab release)",
  download_bytes: 52089522,
  training_data_caveat: null,
  supported: true,
  default: true,
  installing: false,
  install_progress: null,
  install_error: null,
};

/** Answer of GET /sessions/{id}/advice: anterior knee pain with a low saddle. */
export const ADVICE: AdviceOut = {
  session_id: "",
  profile_id: "road-endurance",
  referral: false,
  consult: false,
  measured: true,
  missing_views: ["front"],
  report: {
    symptoms: [{ zone: "knee_front", side: "left", kind: "pain", intensity: 4, triggers: [] }],
    red_flags: [],
    recent_changes: [],
    no_improvement_after_changes: false,
    note: "",
  },
  measurements: { left: { reliable: true, metrics: { knee_bdc_flexion: 47 }, saddle_change_mm: 6 } },
  hypotheses: [
    {
      symptom: 0,
      cause: "saddle_low",
      support: "supported",
      evidence: "CR",
      adjusts: ["saddle_up"],
      likely: false,
      needs_view: null,
    },
    {
      symptom: 0,
      cause: "knee_tracking_in",
      support: "untested",
      evidence: "S",
      adjusts: ["cleat_rotation"],
      likely: false,
      needs_view: "front",
    },
  ],
  plan: [
    {
      adjust: "saddle_up",
      area: "saddle",
      step: 6,
      unit: "mm",
      because: ["saddle_low"],
      symptoms: [0],
      measured: true,
      likely: false,
      now: true,
    },
    {
      adjust: "cleat_rotation",
      area: "feet",
      step: 2,
      unit: "deg",
      because: ["knee_tracking_in"],
      symptoms: [0],
      measured: false,
      likely: false,
      now: false,
    },
  ],
};

export interface Recorded {
  method: string;
  path: string;
  search: string;
  headers: Record<string, string>;
  body: unknown;
}

type Handler = (body: unknown) => { status: number; body?: unknown };

export function fakeEngine(overrides: Record<string, Handler> = {}) {
  const calls: Recorded[] = [];
  const routes: Record<string, Handler> = {
    "GET /sessions": () => ({ status: 200, body: SESSIONS }),
    "GET /jobs": () => ({ status: 200, body: [] }),
    "GET /version": () => ({ status: 200, body: VERSION }),
    "GET /agent": () => ({ status: 200, body: AGENT }),
    "GET /acceleration": () => ({ status: 200, body: ACCELERATION }),
    "GET /models": () => ({ status: 200, body: [MODEL] }),
    "GET /pairing": () => ({ status: 200, body: { state: "idle" } }),
    [`GET /sessions/${SESSION.session.id}`]: () => ({ status: 200, body: SESSION }),
    [`GET /sessions/${SESSION.session.id}/symptoms`]: () => ({
      status: 200,
      body: ADVICE.report,
    }),
    [`GET /sessions/${SESSION.session.id}/advice`]: () => ({ status: 200, body: ADVICE }),
    "GET /profiles": () => ({ status: 200, body: PROFILES }),
    "GET /bikes": () => ({ status: 200, body: BIKES }),
    "GET /bike-settings": () => ({ status: 200, body: BIKE_SETTINGS }),
    ...Object.fromEntries(
      SESSION.captures.map((c) => [
        `GET /captures/${c.id}/angles`,
        () => ({ status: 200, body: ANGLES }),
      ]),
    ),
    [`GET /bikes/${BIKE_HISTORY.bike.id}/analyses`]: () => ({ status: 200, body: BIKE_HISTORY }),
    ...Object.fromEntries(
      ["title", "bike", "settings"].map((field) => [
        `PUT /sessions/${SESSION.session.id}/${field}`,
        () => ({ status: 204 }),
      ]),
    ),
    ...overrides,
  };
  const fetchImpl = (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const href = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(href);
    const method = init?.method ?? "GET";
    const body: unknown = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({
      method,
      path: url.pathname,
      search: url.search,
      headers: (init?.headers ?? {}) as Record<string, string>,
      body,
    });
    const handler = routes[`${method} ${url.pathname}`];
    const answer = handler
      ? handler(body)
      : { status: 404, body: { title: "Not found", status: 404, code: "not_found" } };
    const payload = answer.status === 204 ? null : JSON.stringify(answer.body ?? null);
    return Promise.resolve(new Response(payload, { status: answer.status }));
  };
  const client = new EngineClient(fromPort(4242, "secret"), fetchImpl);
  return { client, calls };
}
