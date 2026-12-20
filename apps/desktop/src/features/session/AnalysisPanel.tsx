import { useTranslation } from "react-i18next";

import type { AnalysisOut, FindingOut, MetricOut } from "../../shared/api/types";
import { formatNumber, percentOn } from "../../shared/format";
import { adviceHeadline, barBounds, findingTone, qualityTone, type Tone } from "./advice";

const ICON: Record<Tone, string> = { ok: "✓", warn: "▲", bad: "⊘" };

export function Badge({ tone, label }: { tone: Tone; label: string }) {
  return (
    <span className={`badge ${tone}`}>
      <span aria-hidden="true">{ICON[tone]}</span>
      {label}
    </span>
  );
}

function FindingCard({ finding, metric }: { finding: FindingOut; metric: MetricOut | undefined }) {
  const { t } = useTranslation();
  const [min, max] = barBounds(finding.low, finding.high, finding.value);
  const tone = findingTone(finding);
  return (
    <div className="card" data-testid={`finding-${finding.metric}`}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span className="muted">{t(`metric.${finding.metric}`)}</span>
        <Badge tone={tone} label={t(`verdict.${finding.verdict}`)} />
      </div>
      <div className="metric">
        {formatNumber(finding.value)}
        <span className="unit">°</span>
      </div>
      <div className="range-bar" aria-hidden="true">
        <div
          className="target"
          style={{
            left: `${percentOn(finding.low, min, max)}%`,
            right: `${100 - percentOn(finding.high, min, max)}%`,
          }}
        />
        {finding.value != null && (
          <div className="value" style={{ left: `${percentOn(finding.value, min, max)}%` }} />
        )}
      </div>
      <p className="muted" style={{ marginBottom: 0 }}>
        {t("metric.target", { low: finding.low, high: finding.high })}
        {metric?.sd != null && <> · {t("metric.spread", { sd: formatNumber(metric.sd, 1) })}</>}
      </p>
    </div>
  );
}

export function AnalysisPanel({ analysis }: { analysis: AnalysisOut }) {
  const { t } = useTranslation();
  const { quality } = analysis;
  return (
    <div className="stack">
      <div className="card">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h2>{t("quality.title")}</h2>
          <Badge tone={qualityTone(quality)} label={t(`quality.${quality.level}`)} />
        </div>
        <p className="muted">
          {t("session.strokes", { count: analysis.strokes })} ·{" "}
          {t("session.cadence", { rpm: formatNumber(analysis.cadence_rpm) })} ·{" "}
          {t("session.side", { side: t(`analyze.${analysis.side}`) })}
        </p>
        {!quality.can_recommend && <p className="error">{t("quality.noAdvice")}</p>}
        {quality.issues.length > 0 && (
          <ul>
            {quality.issues.map((issue) => (
              <li key={issue}>{t(`quality.issue.${issue}`)}</li>
            ))}
          </ul>
        )}
      </div>

      {analysis.recommendations.map((r) => {
        const headline = adviceHeadline(r);
        return (
          <div className="card" key={r.kind} data-testid="advice">
            <h2>{t("advice.title")}</h2>
            <p className="metric" style={{ fontSize: 20 }}>
              {t(headline.key, headline.values)}
            </p>
            <p className="muted">{t(`advice.why.${r.rationale}`)}</p>
            {r.direction !== 0 && <p className="muted">{t("advice.check")}</p>}
          </div>
        );
      })}

      <div className="grid">
        {analysis.findings.map((f) => (
          <FindingCard key={f.metric} finding={f} metric={analysis.metrics[f.metric]} />
        ))}
      </div>
    </div>
  );
}
