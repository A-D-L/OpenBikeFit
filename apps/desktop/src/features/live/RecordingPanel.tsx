import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import type { JobOut, RecordingOut } from "../../shared/api/types";
import { formatNumber } from "../../shared/format";
import { clock, countdownSeconds } from "./recording";

export interface RecordingActions {
  onArm: () => void;
  onStartNow: () => void;
  onStop: () => void;
  onRestart: () => void;
  onCancel: () => void;
}

const STEPS = ["points", "strokes", "angles", "advice"] as const;

/**
 * The reference recording, from the start delay and waiting for a steady cadence to the report
 * (maquette Recording).
 */
export function RecordingPanel({
  recording,
  job,
  actions,
  startDelay,
}: {
  recording: RecordingOut | null;
  job: JobOut | null;
  actions: RecordingActions;
  /** Seconds to get on the bike once armed (0: none). */
  startDelay: number;
}) {
  const { t } = useTranslation();
  const state = recording?.state ?? "idle";

  if (state === "idle" || state === "failed") {
    return (
      <section className="card stack" data-testid="recording">
        {state === "failed" && recording?.error && (
          <p className="error" role="alert">
            {t("recording.failed", {
              error: t(`recording.errors.${recording.error}`, recording.error),
            })}
          </p>
        )}
        <div className="row">
          <button className="primary" onClick={actions.onArm}>
            {t("recording.arm", { seconds: recording?.duration_s ?? 30 })}
          </button>
          <span className="muted caption">
            {startDelay > 0
              ? t("recording.delayCaption", { seconds: startDelay })
              : t("recording.spaceHint")}
          </span>
        </div>
      </section>
    );
  }

  if (state === "countdown" && recording) {
    return (
      <section className="card stack countdown" data-testid="recording">
        <h2>{t("recording.countdownTitle")}</h2>
        {/* Not announced every second; the next card is. */}
        <p className="countdown-number" role="timer" aria-live="off" data-testid="countdown">
          {countdownSeconds(recording.starts_in_s)}
        </p>
        <p className="muted">
          {recording.auto_start ? t("recording.countdownAuto") : t("recording.countdownManual")}
        </p>
        <div className="row">
          <button className="primary" onClick={actions.onStartNow}>
            {t("recording.startNow")}
          </button>
          <button onClick={actions.onCancel}>{t("common.cancel")}</button>
          <span className="muted caption">{t("recording.countdownSpace")}</span>
        </div>
      </section>
    );
  }

  if (state === "armed") {
    return (
      <section className="card stack" data-testid="recording" aria-live="polite">
        <h2>{t("recording.armedTitle")}</h2>
        <p className="muted">{t("recording.armedHelp")}</p>
        <p>
          {t("live.cadence")}{" "}
          <strong className="metric-sm">
            {formatNumber(recording?.cadence_rpm ?? null)} {t("units.rpm")}
          </strong>
        </p>
        <div className="row">
          <button className="primary" onClick={actions.onStartNow}>
            {t("recording.startNow")}
          </button>
          <button onClick={actions.onCancel}>{t("common.cancel")}</button>
        </div>
      </section>
    );
  }

  if (state === "recording" && recording) {
    const percent = Math.min(100, (recording.elapsed_s / recording.duration_s) * 100);
    return (
      <section className="card stack" data-testid="recording" aria-live="polite">
        <div className="card-head">
          <span className="rec">
            <span className="rec-dot" aria-hidden="true" /> REC {clock(recording.elapsed_s)} /{" "}
            {clock(recording.duration_s)}
          </span>
          <span className="metric-sm">
            {formatNumber(recording.cadence_rpm)} {t("units.rpm")}
          </span>
        </div>
        <div className="progress" role="progressbar" aria-valuenow={Math.round(percent)}>
          <div style={{ width: `${String(percent)}%` }} />
        </div>
        <p className="muted">{t("recording.keepSteady")}</p>
        {recording.auto_start && <p className="muted caption">{t("recording.autoStarted")}</p>}
        <div className="row">
          <button onClick={actions.onRestart}>{t("recording.restart")}</button>
          <button onClick={actions.onStop}>{t("recording.stopNow")}</button>
        </div>
      </section>
    );
  }

  if (job?.status === "cancelled") {
    return (
      <section className="card stack" data-testid="recording" aria-live="polite">
        <h2>{t("recording.cancelledTitle")}</h2>
        <p className="muted">{t("recording.cancelledHelp")}</p>
        <div className="row">
          <button onClick={actions.onArm}>{t("recording.again")}</button>
        </div>
      </section>
    );
  }

  // Submitted: the reference analysis (FP32, every frame) runs as a job.
  const progress = job?.progress ?? 0;
  const done = job?.status === "done";
  const reportId = job?.status === "done" ? job.session_id : null;
  const reached = (i: number) => progress >= (i + 1) / (STEPS.length + 1) || done;
  return (
    <section className="card stack" data-testid="recording" aria-live="polite">
      <h2>{done ? t("recording.doneTitle") : t("recording.analysingTitle")}</h2>
      {!done && <p className="muted">{t("recording.analysingHelp")}</p>}
      {job?.status === "failed" ? (
        <p className="error" role="alert">
          {t("recording.failed", { error: job.error })}
        </p>
      ) : (
        <ol className="advice-list">
          {STEPS.map((step, i) => (
            <li key={step}>
              <span className={`advice-mark ${reached(i) ? "ok" : ""}`} aria-hidden="true">
                {reached(i) ? "✓" : "·"}
              </span>
              <div>{t(`recording.steps.${step}`)}</div>
            </li>
          ))}
        </ol>
      )}
      <div className="row">
        {reportId ? (
          <Link className="button primary" to={`/sessions/${reportId}`}>
            {t("recording.openReport")}
          </Link>
        ) : (
          <span className="muted">
            {t(job?.status === "paused" ? "jobs.paused" : "analyze.running", {
              percent: Math.round(progress * 100),
            })}
          </span>
        )}
        <button onClick={actions.onArm}>{t("recording.again")}</button>
      </div>
    </section>
  );
}
