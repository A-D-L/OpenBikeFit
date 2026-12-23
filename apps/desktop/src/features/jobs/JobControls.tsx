// Pause, resume and stop a job (issue #58): in the bar at the top, and on the Analyse page.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useEngine } from "../../shared/api/context";
import type { JobOut } from "../../shared/api/types";

/** What stopping a job costs, for the confirmation. */
function lost(job: JobOut): "live" | "file" | "playback" {
  if (job.kind === "playback") return "playback";
  return job.source === "live" ? "live" : "file";
}

/** What can be done with a job, and the words for where it stands. */
export function useJob(job: JobOut) {
  const { t } = useTranslation();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["jobs"] });
  const pause = useMutation({ mutationFn: engine.pauseJob, onSettled: refresh });
  const resume = useMutation({ mutationFn: engine.resumeJob, onSettled: refresh });
  const cancel = useMutation({ mutationFn: engine.cancelJob, onSettled: refresh });
  const paused = job.status === "paused";
  const stopping = cancel.isPending || cancel.isSuccess; // it ends after the current frame
  const percent = Math.round(job.progress * 100);
  const state = stopping
    ? t("jobs.stopping")
    : job.status === "queued"
      ? t("jobs.queued")
      : paused
        ? t("jobs.paused", { percent })
        : t("jobs.percent", { percent });
  return {
    paused,
    stopping,
    busy: stopping || pause.isPending || resume.isPending,
    percent,
    state,
    error: pause.error ?? resume.error ?? cancel.error,
    toggle: () => {
      (paused ? resume : pause).mutate(job.id);
    },
    cancel: () => {
      cancel.mutate(job.id);
    },
  };
}

export function JobControls({
  job,
  control,
}: {
  job: JobOut;
  control: ReturnType<typeof useJob>;
}) {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  const waiting = job.status === "queued";
  const stopLabel = waiting ? t("jobs.remove") : t("jobs.stop");

  if (confirming && !control.stopping) {
    return (
      <span className="row" role="alertdialog" aria-label={stopLabel}>
        <span>{t(`jobs.confirm.${lost(job)}`)}</span>
        <button className="danger" onClick={control.cancel}>
          {t("jobs.confirmStop")}
        </button>
        <button
          autoFocus
          onClick={() => {
            setConfirming(false);
          }}
        >
          {t("jobs.keep")}
        </button>
      </span>
    );
  }
  return (
    <span className="row">
      {!waiting && (
        <button disabled={control.busy} onClick={control.toggle}>
          {control.paused ? t("jobs.resume") : t("jobs.pause")}
        </button>
      )}
      <button
        className={waiting ? "" : "danger"}
        disabled={control.stopping}
        onClick={() => {
          // An imported file that has not started: nothing is lost, nothing to confirm.
          if (waiting && lost(job) === "file") control.cancel();
          else setConfirming(true);
        }}
      >
        {stopLabel}
      </button>
    </span>
  );
}

export function JobProgress({
  label,
  control,
}: {
  label: string;
  control: ReturnType<typeof useJob>;
}) {
  const { t } = useTranslation();
  return (
    <>
      <div
        className={`progress ${control.paused ? "paused" : ""}`}
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={control.percent}
      >
        <div style={{ width: `${String(control.percent)}%` }} />
      </div>
      {control.error && (
        <p className="error" role="alert">
          {t("common.error", { message: control.error.message })}
        </p>
      )}
    </>
  );
}
