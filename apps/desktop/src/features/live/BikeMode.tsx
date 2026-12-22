import { useEffect } from "react";
import { useTranslation } from "react-i18next";

import type { RecordingOut } from "../../shared/api/types";
import { formatNumber } from "../../shared/format";
import { clock } from "./recording";
import { TargetText } from "./LiveSummaryView";
import { BIKE_METRICS, liveValue, type LiveSummary } from "./summary";

const STATUS_ICON = { ok: "✓", below: "▼", above: "▲", none: "" } as const;

/**
 * Bike mode (maquette BikeMode): three values readable from the saddle, about 3 m away.
 * Full screen, high contrast, no small text that matters; Escape leaves.
 */
export function BikeMode({
  summary,
  recording = null,
  onExit,
}: {
  summary: LiveSummary | null;
  recording?: RecordingOut | null;
  onExit: () => void;
}) {
  const { t } = useTranslation();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onExit();
    };
    window.addEventListener("keydown", onKey);
    // Ask for the whole screen; the overlay already covers the window if this is refused
    // (or not offered, as in tests).
    const root: Partial<Pick<HTMLElement, "requestFullscreen">> = document.documentElement;
    if (root.requestFullscreen) void root.requestFullscreen().catch(() => undefined);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    };
  }, [onExit]);

  return (
    <div className="bike-mode" role="dialog" aria-modal="true" aria-label={t("live.bikeMode")}>
      <header className="bike-head">
        <span>{t("live.bikeTitle")}</span>
        <button onClick={onExit}>{t("live.exitBikeMode")}</button>
      </header>
      <div className="bike-values">
        {BIKE_METRICS.map((metric) => {
          const v = liveValue(summary, metric);
          return (
            <div key={metric} className={`bike-value tone-${v.tone}`} data-testid={`bike-${metric}`}>
              <span className="bike-label">{t(`live.bikeLabel.${metric}`)}</span>
              <span className="bike-number">
                {formatNumber(v.value)}
                {v.value !== null && "°"}
              </span>
              <span className="bike-status">
                {v.status !== "none" && (
                  <>
                    <span aria-hidden="true">{STATUS_ICON[v.status]}</span>{" "}
                    {t(`live.bikeStatus.${v.status}`)}
                  </>
                )}
              </span>
              <span className="bike-target">
                <TargetText v={v} />
              </span>
            </div>
          );
        })}
      </div>
      <footer className="bike-foot">
        <span>
          {t("live.cadence")}{" "}
          <strong>
            {formatNumber(summary?.cadence_rpm ?? null)} {t("units.rpm")}
          </strong>
        </span>
        <span>
          {t("live.reliability")}{" "}
          <strong>
            {summary?.quality_score == null ? "–" : formatNumber(summary.quality_score * 100)} %
          </strong>
        </span>
        <span data-testid="bike-recording">
          {recording?.state === "recording" ? (
            <strong className="rec">
              <span className="rec-dot" aria-hidden="true" /> REC {clock(recording.elapsed_s)} /{" "}
              {clock(recording.duration_s)}
            </strong>
          ) : recording?.state === "armed" ? (
            t("recording.armedShort")
          ) : recording?.state === "submitted" ? (
            t("recording.analysingShort")
          ) : (
            t("recording.spaceHint")
          )}
        </span>
        {summary === null && <span>{t("live.waiting")}</span>}
      </footer>
    </div>
  );
}
