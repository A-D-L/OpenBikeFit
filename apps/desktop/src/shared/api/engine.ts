// Where the engine listens and with which session secret.
//
// In the Tauri app the shell starts the engine and hands port + secret over IPC (never in a URL,
// ARCHITECTURE.md §3). In a plain browser (development) they come from Vite environment variables
// printed by `python -m openbikefit.engine --simulated` (see apps/desktop/README.md).
import { invoke } from "@tauri-apps/api/core";

export interface EngineInfo {
  baseUrl: string;
  wsUrl: string;
  secret: string;
}

interface ShellEngineInfo {
  port: number;
  secret: string;
}

const RETRY_DELAY_MS = 250;
const MAX_ATTEMPTS = 120;

export function isTauri(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

export function fromPort(port: number, secret: string): EngineInfo {
  return {
    baseUrl: `http://127.0.0.1:${port}`,
    wsUrl: `ws://127.0.0.1:${port}`,
    secret,
  };
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** False once the engine started by the shell has died. Always true in a plain browser. */
export async function engineAlive(): Promise<boolean> {
  if (!isTauri()) return true;
  try {
    await invoke<ShellEngineInfo>("engine_info");
    return true;
  } catch {
    return false;
  }
}

export async function restartEngine(): Promise<void> {
  if (isTauri()) await invoke("engine_restart");
}

export async function resolveEngine(): Promise<EngineInfo> {
  if (isTauri()) {
    // The shell answers once the engine has announced its port.
    for (let attempt = 0; attempt < MAX_ATTEMPTS; attempt++) {
      try {
        const info = await invoke<ShellEngineInfo>("engine_info");
        return fromPort(info.port, info.secret);
      } catch {
        await sleep(RETRY_DELAY_MS);
      }
    }
    throw new Error("engine_not_started");
  }
  const port = Number(import.meta.env.VITE_ENGINE_PORT);
  const secret = import.meta.env.VITE_ENGINE_SECRET ?? "";
  if (!Number.isInteger(port) || port <= 0 || secret === "") {
    throw new Error("engine_not_configured");
  }
  return fromPort(port, secret);
}
