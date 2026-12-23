// Reference recording from live mode (maquette Recording): state polled from GET /live.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useEngine } from "../../shared/api/context";
import type { LiveRecordRequest, LiveStatusOut, RecordingOut } from "../../shared/api/types";
import { isFinished } from "../../shared/jobs";

const POLL_MS = 500;
export const RECORD_DURATION_S = 30;
/** Time to get on the bike before recording (issue #43); the engine counts it down. */
export const START_DELAY_S = 10;
export const START_DELAY_OPTIONS = [0, 5, 10, 15, 20, 30] as const;
const DELAY_KEY = "obf.recordDelay";

export type RecordingState = RecordingOut["state"];

/** States in which the rider is on the bike and the screen follows closely. */
export function isActive(state: RecordingState | undefined): boolean {
  return state === "countdown" || state === "armed" || state === "recording";
}

/** Whole seconds left in the start delay; never 0 while still counting (polling lags). */
export function countdownSeconds(startsIn: number | null): number {
  return Math.max(1, Math.ceil(startsIn ?? 0));
}

/** The rider's start delay, kept between launches; one of START_DELAY_OPTIONS. */
export function loadStartDelay(): number {
  try {
    const raw = window.localStorage.getItem(DELAY_KEY);
    const value = raw === null || raw.trim() === "" ? Number.NaN : Number(raw);
    return START_DELAY_OPTIONS.find((option) => option === value) ?? START_DELAY_S;
  } catch {
    return START_DELAY_S; // storage refused: the default delay is safe
  }
}

export function saveStartDelay(seconds: number): void {
  try {
    window.localStorage.setItem(DELAY_KEY, String(seconds));
  } catch {
    // Nothing to do: the default delay comes back next time.
  }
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
    refetchInterval: (q) => (isFinished(q.state.data?.status) ? false : POLL_MS),
  });
  /** Stop and start again (Space, "Arrêter et recommencer"). */
  const restart = async (body: LiveRecordRequest) => {
    update(await engine.liveRecordCancel());
    update(await engine.liveRecord(body));
  };
  const error = arm.error ?? stop.error ?? cancel.error;
  return { recording, job: job.data ?? null, arm, stop, cancel, restart, error };
}
