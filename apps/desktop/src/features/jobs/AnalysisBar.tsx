// The analysis in progress, at the top of every page (issue #58): pause, resume, stop.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation } from "react-router";

import { useEngine } from "../../shared/api/context";
import type { JobOut } from "../../shared/api/types";
import { isFinished } from "../../shared/jobs";
import { JobControls, JobProgress, useJob } from "./JobControls";
import { ACTIVE_POLL_MS, useJobs } from "./useJobs";

const LIST_PATH = "/analyses";

export function AnalysisBar() {
  const queryClient = useQueryClient();
  const { pathname } = useLocation();
  const jobs = useJobs();
  const current = jobs.data?.[0];
  const currentId = current?.id ?? null;
  const analysisId = current?.kind === "analysis" ? current.id : null;
  // The last analysis seen, to say how it ended wherever the rider is by then. The video to
  // replay may still be in preparation: the report does not wait for it (issue #64).
  const [seenId, setSeenId] = useState<string | null>(null);

  useEffect(() => {
    if (analysisId !== null) setSeenId(analysisId);
    // Another job, or none any more: the previous one may have added an analysis.
    return () => {
      if (currentId === null) return;
      for (const key of ["sessions", "session", "bike-analyses"]) {
        void queryClient.invalidateQueries({ queryKey: [key] });
      }
    };
  }, [currentId, analysisId, queryClient]);

  return (
    <>
      {seenId !== null && seenId !== currentId && (
        <FinishedJob
          key={seenId}
          id={seenId}
          onDismiss={() => {
            setSeenId(null);
          }}
        />
      )}
      {/* The Analyse page lists it itself, with the same buttons. */}
      {current && pathname !== LIST_PATH && (
        <CurrentJob key={current.id} job={current} waiting={(jobs.data?.length ?? 1) - 1} />
      )}
    </>
  );
}

function CurrentJob({ job, waiting }: { job: JobOut; waiting: number }) {
  const { t } = useTranslation();
  const control = useJob(job);
  const what =
    job.kind === "playback"
      ? t("jobs.playback")
      : job.source === "live"
        ? t("jobs.live")
        : t("jobs.file", { name: job.name ?? "" });
  return (
    <section className="job-bar" aria-label={t("jobs.label")} data-testid="job-bar">
      <div className="job-bar-row">
        <span>
          <strong>{what}</strong> <span className="muted job-state">{control.state}</span>
          {waiting > 0 && (
            <span className="muted"> · {t("jobs.waiting", { count: waiting })}</span>
          )}
        </span>
        <JobControls job={job} control={control} />
      </div>
      <JobProgress label={what} control={control} />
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
    <section className="job-bar" aria-label={t("jobs.endLabel")} data-testid="job-end">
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
