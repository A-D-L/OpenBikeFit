import { useQuery } from "@tanstack/react-query";

import { useEngine } from "../../shared/api/context";

export const ACTIVE_POLL_MS = 1000;
const IDLE_POLL_MS = 3000; // a recording is handed over to the analysis by the engine itself

/** Jobs running, paused or waiting, the current one first. */
export function useJobs() {
  const engine = useEngine();
  return useQuery({
    queryKey: ["jobs"],
    queryFn: engine.jobs,
    refetchInterval: (q) => (q.state.data?.length ? ACTIVE_POLL_MS : IDLE_POLL_MS),
  });
}
