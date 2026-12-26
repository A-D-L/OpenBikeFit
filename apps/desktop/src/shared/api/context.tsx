import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { EngineClient } from "./client";
import { engineAlive, resolveEngine, restartEngine } from "./engine";

const ALIVE_POLL_MS = 2000;

type EngineState =
  | { status: "connecting" }
  | { status: "ready"; client: EngineClient }
  | { status: "error"; reason: string }
  | { status: "stopped" }; // it was running and died: `restart` starts it again

interface EngineContextValue {
  state: EngineState;
  restart: () => void;
}

const EngineContext = createContext<EngineContextValue>({
  state: { status: "connecting" },
  restart: () => undefined,
});

export function EngineProvider({
  children,
  client,
}: {
  children: ReactNode;
  client?: EngineClient;
}) {
  const [state, setState] = useState<EngineState>(
    client ? { status: "ready", client } : { status: "connecting" },
  );
  const connecting = state.status === "connecting";
  const ready = state.status === "ready";

  useEffect(() => {
    if (client || !connecting) return;
    let cancelled = false;
    resolveEngine()
      .then((info) => {
        if (!cancelled) setState({ status: "ready", client: new EngineClient(info) });
      })
      .catch((e: unknown) => {
        if (!cancelled) setState({ status: "error", reason: String(e) });
      });
    return () => {
      cancelled = true;
    };
  }, [client, connecting]);

  // A crash (graphics driver…) takes the engine away: say so instead of waiting for ever.
  useEffect(() => {
    if (client || !ready) return;
    let cancelled = false;
    const timer = setInterval(() => {
      void engineAlive().then((alive) => {
        if (!alive && !cancelled) setState({ status: "stopped" });
      });
    }, ALIVE_POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [client, ready]);

  const restart = useCallback(() => {
    restartEngine().then(
      () => {
        setState({ status: "connecting" });
      },
      (e: unknown) => {
        setState({ status: "error", reason: String(e) });
      },
    );
  }, []);

  const value = useMemo(() => ({ state, restart }), [state, restart]);
  return <EngineContext.Provider value={value}>{children}</EngineContext.Provider>;
}

export function useEngineState(): EngineState {
  return useContext(EngineContext).state;
}

export function useRestartEngine(): () => void {
  return useContext(EngineContext).restart;
}

/** The engine client; only call below a screen that waited for `status === "ready"`. */
export function useEngine(): EngineClient {
  const { state } = useContext(EngineContext);
  if (state.status !== "ready") throw new Error("engine is not ready");
  return state.client;
}
