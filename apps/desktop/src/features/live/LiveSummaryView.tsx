import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { formatNumber } from "../../shared/format";
import { RangeBar } from "../../shared/ui/RangeBar";
import { Badge } from "../../shared/ui/Badge";
import { liveValue, type LiveSummary, type LiveValue } from "./summary";

function Unit({ children }: { children: string }) {
  return <span className="unit">{children}</span>;
}

/** "cible 40–55°", or nothing when the profile has no range for this measure. */
export function TargetText({ v }: { v: LiveValue }) {
  const { t } = useTranslation();
  if (!v.finding) return null;
  return <>{t("live.target", { low: v.finding.low, high: v.finding.high })}</>;
}

function KneeCard({ v }: { v: LiveValue }) {
  const { t } = useTranslation();
  return (
    <section className="card stack tight" data-testid="live-knee">
      <div className="card-head">
        <span className="muted">{t("live.short.knee_bdc_flexion")}</span>
        {v.finding && v.value !== null && v.tone !== "neutral" && (
          <Badge tone={v.tone} label={t(`verdict.${v.finding.verdict}`)} />
        )}
      </div>
      <span className="metric metric-lg">
        {formatNumber(v.value)}
        <Unit>°</Unit>
      </span>
      {v.finding && <RangeBar low={v.finding.low} high={v.finding.high} value={v.value} />}
      <span className="muted caption">
        <TargetText v={v} />
        {v.sd !== null && <> · {t("metric.spread", { sd: formatNumber(v.sd, 1) })}</>}
      </span>
    </section>
  );
}

function Tile({
  label,
  value,
  unit,
  note,
  tone = "neutral",
  testId,
}: {
  label: string;
  value: string;
  unit: string;
  note?: ReactNode;
  tone?: LiveValue["tone"];
  testId?: string;
}) {
  return (
    <div className="tile" data-testid={testId}>
      <span className="muted caption">{label}</span>
      <span className="metric">
        {value}
        <Unit>{unit}</Unit>
      </span>
      {note && <span className={`caption tone-${tone}`}>{note}</span>}
    </div>
  );
}

const TILES = ["hip_closed_angle", "back_angle", "elbow_flexion", "ankle_bdc_angle"] as const;

/** Beside the video: knee at the bottom of the stroke, then the other values. */
export function LiveSummaryView({
  summary,
  started = true,
}: {
  summary: LiveSummary | null;
  /** Nothing to wait for before live mode starts. */
  started?: boolean;
}) {
  const { t } = useTranslation();
  const note = (v: LiveValue) =>
    v.status === "none" ? (
      t("live.noTarget")
    ) : (
      <>
        {t(`live.status.${v.status}`)} · <TargetText v={v} />
      </>
    );
  return (
    <div className="stack" aria-live="off">
      {started && summary === null && <p className="muted">{t("live.waiting")}</p>}
      <KneeCard v={liveValue(summary, "knee_bdc_flexion")} />
      <div className="tiles two">
        <Tile
          label={t("live.cadence")}
          value={formatNumber(summary?.cadence_rpm ?? null)}
          unit={` ${t("units.rpm")}`}
          testId="live-cadence"
        />
        {TILES.map((metric) => {
          const v = liveValue(summary, metric);
          return (
            <Tile
              key={metric}
              label={t(`live.short.${metric}`)}
              value={formatNumber(v.value)}
              unit="°"
              note={summary && note(v)}
              tone={v.tone}
              testId={`live-${metric}`}
            />
          );
        })}
        <Tile
          label={t("live.reliability")}
          value={summary?.quality_score == null ? "–" : formatNumber(summary.quality_score * 100)}
          unit=" %"
          note={summary ? t("live.strokes", { count: summary.strokes }) : null}
        />
      </div>
    </div>
  );
}
