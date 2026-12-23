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
    if (pathname === LIST_PATH) return null; // the page lists it, with the same buttons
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
          <strong>{what}</strong> <span className="muted metric-sm">{control.state}</span>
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
