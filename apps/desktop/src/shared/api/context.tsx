import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { EngineClient } from "./client";
import { resolveEngine } from "./engine";

type EngineState =
  | { status: "connecting" }
  | { status: "ready"; client: EngineClient }
  | { status: "error"; reason: string };

const EngineContext = createContext<EngineState>({ status: "connecting" });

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

  useEffect(() => {
    if (client) return;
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
  }, [client]);

  return <EngineContext.Provider value={state}>{children}</EngineContext.Provider>;
}

export function useEngineState(): EngineState {
  return useContext(EngineContext);
}

/** The engine client; only call below a screen that waited for `status === "ready"`. */
export function useEngine(): EngineClient {
  const state = useContext(EngineContext);
  if (state.status !== "ready") throw new Error("engine is not ready");
  return state.client;
}
