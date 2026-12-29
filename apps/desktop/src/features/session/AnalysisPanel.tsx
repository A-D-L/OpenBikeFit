import { useTranslation } from "react-i18next";

import type {
  AnalysisOut,
  FindingOut,
  MetricOut,
  QualityOut,
  RecommendationOut,
} from "../../shared/api/types";
import { formatNumber } from "../../shared/format";
import { Badge } from "../../shared/ui/Badge";
import { RangeBar } from "../../shared/ui/RangeBar";
import { adviceHeadline, findingTone, qualityTone } from "./advice";

const QUALITY_COMPONENTS = ["keypoints", "repeatability", "strokes", "framing"] as const;

/** "Pourquoi ?" (CHARTE.md, principle 4): what the measure means and why its range matters. */
export function Why({ metric }: { metric: string }) {
  const { t, i18n } = useTranslation();
  const key = `report.explain.${metric}`;
  if (!i18n.exists(key)) return null;
  return (
    <details className="why">
      <summary>{t("report.why")}</summary>
      <p>{t(key)}</p>
    </details>
  );
}

function Percent({ value }: { value: number | null | undefined }) {
  return <>{value == null ? "–" : `${formatNumber(value * 100)} %`}</>;
}

function QualityCard({
  quality,
  analysis,
  mmPerPx,
}: {
  quality: QualityOut;
  analysis: AnalysisOut;
  mmPerPx: number | null;
}) {
  const { t } = useTranslation();
  return (
    <section className="card quality" data-testid="quality">
      <div className="quality-score">
        <span className="metric metric-lg">
          <Percent value={quality.score} />
        </span>
        <div className="stack tight">
          <h2>{t("quality.title")}</h2>
          <Badge tone={qualityTone(quality)} label={t(`quality.${quality.level}`)} />
        </div>
      </div>
      <ul className="facts">
        {QUALITY_COMPONENTS.map((name) => (
          <li key={name}>
            <span className="muted">{t(`report.component.${name}`)}</span>
            <span className="metric-sm">
              <Percent value={quality.components[name]} />
            </span>
          </li>
        ))}
        <li>
          <span className="muted">{t("session.strokes", { count: analysis.strokes })}</span>
          <span className="metric-sm">
            {t("session.cadence", { rpm: formatNumber(analysis.cadence_rpm) })}
          </span>
        </li>
        <li>
          <span className="muted">
            {mmPerPx == null
              ? t("report.noScale")
              : t("report.scale", { mmPerPx: formatNumber(mmPerPx, 3) })}
          </span>
        </li>
      </ul>
      {!quality.can_recommend && (
        <p className="error" role="status">
          {t("quality.noAdvice")}
        </p>
      )}
      {quality.issues.length > 0 && (
        <ul>
          {quality.issues.map((issue) => (
            <li key={issue}>{t(`quality.issue.${issue}`)}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Recommendations({ items }: { items: RecommendationOut[] }) {
  const { t } = useTranslation();
  if (items.length === 0) return null;
  return (
    <section className="card">
      <h2>{t("report.recommendations")}</h2>
      <ol className="advice-list">
        {items.map((r) => {
          const headline = adviceHeadline(r);
          return (
            <li key={r.kind} data-testid="advice">
              <span className={`advice-mark ${r.direction === 0 ? "ok" : "todo"}`} aria-hidden="true">
                {r.direction === 0 ? "✓" : ""}
              </span>
              <div>
                <strong>{t(headline.key, headline.values)}</strong>
                <p className="muted">
                  {t(`advice.why.${r.rationale}`)}
                  {r.direction !== 0 && <> {t("advice.check")}</>}
                </p>
                <Why metric="knee_bdc_flexion" />
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function FindingCard({ finding, metric }: { finding: FindingOut; metric: MetricOut | undefined }) {
  const { t } = useTranslation();
  const tone = findingTone(finding);
  return (
    <div className="card" data-testid={`finding-${finding.metric}`}>
      <div className="card-head">
        <span className="muted">{t(`metric.${finding.metric}`)}</span>
        <Badge tone={tone} label={t(`verdict.${finding.verdict}`)} />
      </div>
      <div className="metric">
        {formatNumber(finding.value)}
        <span className="unit">°</span>
      </div>
      <RangeBar low={finding.low} high={finding.high} value={finding.value} />
      <p className="muted" style={{ marginBottom: 0 }}>
        {t("metric.target", { low: finding.low, high: finding.high })}
        {metric?.sd != null && <> · {t("metric.spread", { sd: formatNumber(metric.sd, 1) })}</>}
      </p>
      <Why metric={finding.metric} />
    </div>
  );
}

/** Measures few riders need, folded away; none has a target range (issue #74). */
const DETAILS = new Set([
  "ankle_min_angle",
  "ankle_max_angle",
  "hip_open_angle",
  "hip_range_of_motion",
  "hip_vertical_travel",
]);

/** A measure without a target range in the profile: shown for information only. */
function InfoCard({ metric }: { metric: MetricOut }) {
  const { t } = useTranslation();
  return (
    <div className="card" data-testid={`info-${metric.name}`}>
      <div className="card-head">
        <span className="muted">{t(`metric.${metric.name}`)}</span>
        <span className="badge neutral">{t("report.info")}</span>
      </div>
      <div className="metric">
        {formatNumber(metric.median)}
        <span className="unit">{t(`unitAfter.${metric.unit}`)}</span>
      </div>
      {metric.sd != null && (
        <p className="muted" style={{ marginBottom: 0 }}>
          {t("metric.spread", { sd: formatNumber(metric.sd, 1) })}
        </p>
      )}
      <Why metric={metric.name} />
    </div>
  );
}

export function AnalysisPanel({
  analysis,
  mmPerPx = null,
  profileName,
}: {
  analysis: AnalysisOut;
  mmPerPx?: number | null;
  profileName?: string;
}) {
  const { t } = useTranslation();
  const ranged = new Set(analysis.findings.map((f) => f.metric));
  const others = Object.values(analysis.metrics).filter((m) => !ranged.has(m.name));
  const details = others.filter((m) => DETAILS.has(m.name) && m.median != null);
  return (
    <div className="stack">
      <div className="split">
        <QualityCard quality={analysis.quality} analysis={analysis} mmPerPx={mmPerPx} />
        <Recommendations items={analysis.recommendations} />
      </div>
      <section className="stack">
        <h2>{t("report.measures", { profile: profileName ?? "–" })}</h2>
        <div className="grid">
          {analysis.findings.map((f) => (
            <FindingCard key={f.metric} finding={f} metric={analysis.metrics[f.metric]} />
          ))}
          {others
            .filter((m) => !DETAILS.has(m.name))
            .map((m) => (
              <InfoCard key={m.name} metric={m} />
            ))}
        </div>
        {details.length > 0 && (
          <details className="more" data-testid="more-measures">
            <summary>{t("report.more", { count: details.length })}</summary>
            <p className="muted">{t("report.moreHelp")}</p>
            <div className="grid">
              {details.map((m) => (
                <InfoCard key={m.name} metric={m} />
              ))}
            </div>
          </details>
        )}
      </section>
    </div>
  );
}
