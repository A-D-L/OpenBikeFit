// The analysis in progress, at the top of every page (issue #58): pause, resume, stop.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation } from "react-router";

import { useEngine } from "../../shared/api/context";
import type { JobOut } from "../../shared/api/types";
import { isFinished } from "../../shared/jobs";

const ACTIVE_POLL_MS = 1000;
const IDLE_POLL_MS = 3000; // a recording is handed over to the analysis by the engine itself

export function AnalysisBar() {
  const engine = useEngine();
  const queryClient = useQueryClient();
  const jobs = useQuery({
    queryKey: ["jobs"],
    queryFn: engine.jobs,
    refetchInterval: (q) => (q.state.data?.length ? ACTIVE_POLL_MS : IDLE_POLL_MS),
  });
  const current = jobs.data?.[0];
  const currentId = current?.id ?? null;
  // The last job seen, to say how it ended wherever the rider is by then.
  const [seenId, setSeenId] = useState<string | null>(null);

  useEffect(() => {
    if (currentId !== null) setSeenId(currentId);
    // Another job, or none any more: the previous one may have added an analysis.
    return () => {
      if (currentId === null) return;
      for (const key of ["sessions", "bike-analyses"]) {
        void queryClient.invalidateQueries({ queryKey: [key] });
      }
    };
  }, [currentId, queryClient]);

  if (current) {
    return <CurrentJob key={current.id} job={current} waiting={(jobs.data?.length ?? 1) - 1} />;
  }
  if (seenId === null) return null;
  return (
    <FinishedJob
      key={seenId}
      id={seenId}
      onDismiss={() => {
        setSeenId(null);
      }}
    />
  );
}

function CurrentJob({ job, waiting }: { job: JobOut; waiting: number }) {
  const { t } = useTranslation();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["jobs"] });
  const pause = useMutation({ mutationFn: engine.pauseJob, onSettled: refresh });
  const resume = useMutation({ mutationFn: engine.resumeJob, onSettled: refresh });
  const cancel = useMutation({ mutationFn: engine.cancelJob, onSettled: refresh });

  const paused = job.status === "paused";
  const stopping = cancel.isPending || cancel.isSuccess; // it ends after the current frame
  const percent = Math.round(job.progress * 100);
  const what =
    job.kind === "playback"
      ? t("jobs.playback")
      : job.source === "live"
        ? t("jobs.live")
        : t("jobs.file", { name: job.name ?? "" });
  const state = stopping
    ? t("jobs.stopping")
    : paused
      ? t("jobs.paused", { percent })
      : t("jobs.percent", { percent });
  const lost =
    job.kind === "playback" ? "playback" : job.source === "live" ? "live" : ("file" as const);
  const error = pause.error ?? resume.error ?? cancel.error;

  return (
    <section className="job-bar" aria-label={t("jobs.label")} data-testid="job-bar">
      <div className="job-bar-row">
        <span>
          <strong>{what}</strong> <span className="muted metric-sm">{state}</span>
          {waiting > 0 && (
            <span className="muted"> · {t("jobs.waiting", { count: waiting })}</span>
          )}
        </span>
        {confirming && !stopping ? (
          <span className="row" role="alertdialog" aria-label={t("jobs.stop")}>
            <span>{t(`jobs.confirm.${lost}`)}</span>
            <button
              className="danger"
              onClick={() => {
                cancel.mutate(job.id);
              }}
            >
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
        ) : (
          <span className="row">
            {job.status !== "queued" && (
              <button
                disabled={stopping || pause.isPending || resume.isPending}
                onClick={() => {
                  (paused ? resume : pause).mutate(job.id);
                }}
              >
                {paused ? t("jobs.resume") : t("jobs.pause")}
              </button>
            )}
            <button
              className="danger"
              disabled={stopping}
              onClick={() => {
                setConfirming(true);
              }}
            >
              {t("jobs.stop")}
            </button>
          </span>
        )}
      </div>
      <div
        className={`progress ${paused ? "paused" : ""}`}
        role="progressbar"
        aria-label={what}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
      >
        <div style={{ width: `${String(percent)}%` }} />
      </div>
      {error && (
        <p className="error" role="alert">
          {t("common.error", { message: error.message })}
        </p>
      )}
    </section>
  );
}

/** How the last analysis ended, until dismissed. Silent when the rider already sees it. */
function FinishedJob({ id, onDismiss }: { id: string; onDismiss: () => void }) {
  const { t } = useTranslation();
  const engine = useEngine();
  const { pathname } = useLocation();
  const query = useQuery({
    queryKey: ["job", id, "end"],
    queryFn: () => engine.job(id),
    refetchInterval: (q) => (isFinished(q.state.data?.status) ? false : ACTIVE_POLL_MS),
  });
  const job = query.data;
  const report = job?.session_id ? `/sessions/${job.session_id}` : null;
  const onReport = report !== null && pathname === report;
  useEffect(() => {
    if (onReport) onDismiss();
  }, [onReport, onDismiss]);

  if (job?.kind !== "analysis" || onReport) return null;
  if (job.status !== "done" && job.status !== "failed") return null;
  return (
    <section className="job-bar" aria-label={t("jobs.label")} data-testid="job-bar">
      <div className="job-bar-row" role="status">
        {job.status === "done" ? (
          <strong>{t("jobs.done")}</strong>
        ) : (
          <span className="error">{t("analyze.failed", { error: job.error })}</span>
        )}
        <span className="row">
          {report && job.status === "done" && (
            <Link className="button primary" to={report}>
              {t("recording.openReport")}
            </Link>
          )}
          <button onClick={onDismiss}>{t("jobs.dismiss")}</button>
        </span>
      </div>
    </section>
  );
}
