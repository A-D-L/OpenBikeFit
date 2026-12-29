// Every analysis, in progress and done, and the two ways to start one (issue #59).
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useAnalysisTitle } from "../../shared/analysisTitle";
import { useEngine } from "../../shared/api/context";
import type { BikeOut, JobOut, SessionListItem } from "../../shared/api/types";
import { DeleteAnalysisButton } from "../../shared/deleteAnalysis";
import { formatDate, formatNumber } from "../../shared/format";
import { Badge } from "../../shared/ui/Badge";
import { QueryState } from "../../shared/ui/QueryState";
import { JobControls, JobProgress, useJob } from "../jobs/JobControls";
import { useJobs } from "../jobs/useJobs";

type Level = NonNullable<SessionListItem["quality_level"]>;
const LEVEL_TONE: Record<Level, "ok" | "warn" | "bad"> = { high: "ok", medium: "warn", low: "bad" };

function JobRow({ job, bikes }: { job: JobOut; bikes: BikeOut[] }) {
  const { t } = useTranslation();
  const control = useJob(job);
  const name =
    job.kind === "playback"
      ? t("jobs.playback")
      : job.source === "live"
        ? t("analyses.liveJob")
        : (job.name ?? "");
  const bike = bikes.find((b) => b.id === job.bike_id)?.name;
  const context = [bike, job.view && t(`analyses.views.${job.view}`)].filter(Boolean);
  return (
    <li className="job-row" data-testid="job-row">
      <div className="job-bar-row">
        <span>
          <strong>{name}</strong>
          <br />
          <span className="muted">
            {context.map((c) => `${String(c)} · `).join("")}
            <span className="job-state">{control.state}</span>
          </span>
        </span>
        <JobControls job={job} control={control} />
      </div>
      {job.status !== "queued" && <JobProgress label={name} control={control} />}
    </li>
  );
}

function AnalysisRow({ item }: { item: SessionListItem }) {
  const { t } = useTranslation();
  const title = useAnalysisTitle();
  const views = item.views.map((v) => t(`analyses.views.${v}`)).join(", ");
  const context = [
    item.bike?.name ?? t("home.noContext"),
    views,
    formatDate(item.session.created_at),
    item.session.note,
  ].filter(Boolean);
  return (
    <li className="session-row">
      <Link to={`/sessions/${item.session.id}`} className="analysis-link">
        <span>
          <strong>{title(item.session)}</strong>
          <br />
          <span className="muted">{context.join(" · ")}</span>
        </span>
        <span>
          <span className="muted caption">{t("analyses.knee")}</span>
          <br />
          <strong className="metric-sm">
            {item.knee_bdc_flexion == null ? "–" : `${formatNumber(item.knee_bdc_flexion)}°`}
          </strong>
        </span>
        <span>
          {item.quality_level && (
            <Badge
              tone={LEVEL_TONE[item.quality_level]}
              label={t(`quality.${item.quality_level}`)}
            />
          )}
        </span>
        <span className="open-link">{t("sessions.open")}</span>
      </Link>
      <DeleteAnalysisButton id={item.session.id} title={title(item.session)} />
    </li>
  );
}

export function AnalysesPage() {
  const { t } = useTranslation();
  const engine = useEngine();
  const jobs = useJobs();
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: engine.sessions });
  const bikes = useQuery({ queryKey: ["bikes"], queryFn: engine.bikes });
  const active = jobs.data ?? [];

  return (
    <div className="stack">
      <div className="header-row">
        <header className="page-header">
          <h1>{t("analyses.title")}</h1>
          <p className="muted">{t("analyses.intro")}</p>
        </header>
        <div className="row">
          <Link className="button" to="/analyses/file">
            {t("analyses.file")}
          </Link>
          <Link className="button primary" to="/analyses/live">
            {t("analyses.live")}
          </Link>
        </div>
      </div>
      {active.length > 0 && (
        <section aria-labelledby="in-progress">
          <h2 id="in-progress">{t("analyses.inProgress")}</h2>
          <ul className="plain card">
            {active.map((job) => (
              <JobRow key={job.id} job={job} bikes={bikes.data ?? []} />
            ))}
          </ul>
        </section>
      )}
      <section aria-labelledby="finished">
        <h2 id="finished">{t("analyses.finished")}</h2>
        <QueryState query={sessions}>
          {(list) =>
            list.length === 0 ? (
              <p className="card muted">{t("sessions.empty")}</p>
            ) : (
              <ul className="plain card session-list" data-testid="analyses">
                {list.map((s) => (
                  <AnalysisRow key={s.session.id} item={s} />
                ))}
              </ul>
            )
          }
        </QueryState>
      </section>
    </div>
  );
}
