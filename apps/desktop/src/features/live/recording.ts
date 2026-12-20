// Reference recording from live mode (maquette Recording): state polled from GET /live.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useEngine } from "../../shared/api/context";
import type { LiveRecordRequest, LiveStatusOut, RecordingOut } from "../../shared/api/types";

const POLL_MS = 500;
export const RECORD_DURATION_S = 30;

export type RecordingState = RecordingOut["state"];

/** States in which the rider is on the bike and the screen follows closely. */
export function isActive(state: RecordingState | undefined): boolean {
  return state === "armed" || state === "recording";
}

/** "0:19" */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(s / 60))}:${String(s % 60).padStart(2, "0")}`;
}

export function useRecording(running: boolean) {
  const engine = useEngine();
  const queryClient = useQueryClient();
  const status = useQuery({
    queryKey: ["live-status"],
    queryFn: engine.liveStatus,
    enabled: running,
    refetchInterval: (q) => (isActive(q.state.data?.recording?.state) ? POLL_MS : false),
  });
  const recording = running ? (status.data?.recording ?? null) : null;
  const update = (st: LiveStatusOut) => {
    queryClient.setQueryData(["live-status"], st);
  };
  const arm = useMutation({
    mutationFn: (body: LiveRecordRequest) => engine.liveRecord(body),
    onSuccess: update,
  });
  const stop = useMutation({ mutationFn: engine.liveRecordStop, onSuccess: update });
  const cancel = useMutation({ mutationFn: engine.liveRecordCancel, onSuccess: update });
  const jobId = recording?.state === "submitted" ? recording.job_id : null;
  const job = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => engine.job(jobId ?? ""),
    enabled: jobId !== null,
    refetchInterval: (q) =>
      q.state.data?.status === "done" || q.state.data?.status === "failed" ? false : POLL_MS,
  });
  /** Stop and start again (Space, "Arrêter et recommencer"). */
  const restart = async (body: LiveRecordRequest) => {
    update(await engine.liveRecordCancel());
    update(await engine.liveRecord(body));
  };
  const error = arm.error ?? stop.error ?? cancel.error;
  return { recording, job: job.data ?? null, arm, stop, cancel, restart, error };
}
