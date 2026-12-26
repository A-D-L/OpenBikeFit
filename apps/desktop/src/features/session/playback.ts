// Replay of a capture with its skeleton (issue #42): player settings and the job that prepares
// the playback copy of captures analysed before copies existed.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { useEngine } from "../../shared/api/context";
import { isFinished } from "../../shared/jobs";
import { useJobs } from "../jobs/useJobs";

const POLL_MS = 500;
/** Playback speeds offered; fitters study the pedal stroke slowly. */
export const SPEEDS = [0.25, 0.5, 1] as const;
export const DEFAULT_SPEED = 0.5;

/**
 * Follow the preparation of a capture's playback copy: the one the engine starts by itself after
 * an analysis (issue #64), or one asked for with `start`.
 */
export function usePreparePlayback(captureId: string) {
  const engine = useEngine();
  const queryClient = useQueryClient();
  const prepare = useMutation({ mutationFn: () => engine.preparePlayback(captureId) });
  const jobs = useJobs();
  const activeId =
    jobs.data?.find((j) => j.kind === "playback" && j.capture_id === captureId)?.id ?? null;
  const [jobId, setJobId] = useState<string | null>(null);
  const latest = activeId ?? prepare.data?.id ?? null;
  useEffect(() => {
    if (latest !== null) setJobId(latest); // kept once over: how it ended matters
  }, [latest]);
  const job = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => engine.job(jobId ?? ""),
    enabled: jobId !== null,
    refetchInterval: (q) => (isFinished(q.state.data?.status) ? false : POLL_MS),
  });
  const status = job.data?.status;
  useEffect(() => {
    if (status === "done") void queryClient.invalidateQueries({ queryKey: ["session"] });
  }, [status, queryClient]);
  const running = prepare.isPending || (status !== undefined && !isFinished(status));
  const error = prepare.error?.message ?? (status === "failed" ? (job.data?.error ?? "") : null);
  const start = () => {
    prepare.mutate();
  };
  return { start, running, progress: job.data?.progress ?? 0, error };
}
