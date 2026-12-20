import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { linePath, makeScale, ticks, type Box } from "../../shared/chart/series";
import { formatNumber } from "../../shared/format";
import { RangeBar } from "../../shared/ui/RangeBar";
import { Badge } from "../session/AnalysisPanel";
import { liveValue, type LiveSummary, type LiveValue } from "./summary";

const SPARK: Box = { width: 300, height: 90, left: 34, top: 6, bottom: 6 };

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

export function KneeSparkline({
  ts,
  values,
  band,
}: {
  ts: number[];
  values: (number | null)[];
  band: [number, number] | null;
}) {
  const { t } = useTranslation();
  const scale = makeScale(ts, values, band, SPARK, 20);
  return (
    <svg
      viewBox={`0 0 ${String(SPARK.width)} ${String(SPARK.height)}`}
      className="chart"
      role="img"
      aria-label={t("live.spark")}
    >
      {band && (
        <rect
          className="chart-band"
          x={SPARK.left}
          width={SPARK.width - SPARK.left}
          y={scale.y(band[1])}
          height={scale.y(band[0]) - scale.y(band[1])}
        />
      )}
      {ticks(scale, 2).map((v) => (
        <text key={v} className="chart-label" x={SPARK.left - 6} y={scale.y(v) + 4} textAnchor="end">
          {v}°
        </text>
      ))}
      <path className="chart-line" d={linePath(ts, values, scale)} />
    </svg>
  );
}

/** Right-hand column of live mode: knee at the bottom of the stroke, then the other values. */
export function LiveSummaryView({
  summary,
  spark,
}: {
  summary: LiveSummary | null;
  spark: { ts: number[]; values: (number | null)[] };
}) {
  const { t } = useTranslation();
  const knee = liveValue(summary, "knee_bdc_flexion");
  const hip = liveValue(summary, "hip_closed_angle");
  const back = liveValue(summary, "back_angle");
  const band: [number, number] | null = knee.finding ? [knee.finding.low, knee.finding.high] : null;
  const status = (v: LiveValue) =>
    v.status === "none" ? null : (
      <>
        {t(`live.status.${v.status}`)} · <TargetText v={v} />
      </>
    );
  return (
    <div className="stack" aria-live="off">
      {summary === null && <p className="muted">{t("live.waiting")}</p>}
      <KneeCard v={knee} />
      <div className="tiles two">
        <Tile
          label={t("live.cadence")}
          value={formatNumber(summary?.cadence_rpm ?? null)}
          unit={` ${t("units.rpm")}`}
          testId="live-cadence"
        />
        <Tile
          label={t("live.short.hip_closed_angle")}
          value={formatNumber(hip.value)}
          unit="°"
          note={status(hip)}
          tone={hip.tone}
        />
        <Tile
          label={t("live.short.back_angle")}
          value={formatNumber(back.value)}
          unit="°"
          note={status(back)}
          tone={back.tone}
          testId="live-back"
        />
        <Tile
          label={t("live.reliability")}
          value={summary?.quality_score == null ? "–" : formatNumber(summary.quality_score * 100)}
          unit=" %"
          note={summary ? t("live.strokes", { count: summary.strokes }) : null}
        />
      </div>
      <section className="card stack tight">
        <span className="muted caption">{t("live.spark")}</span>
        <KneeSparkline ts={spark.ts} values={spark.values} band={band} />
      </section>
    </div>
  );
}
