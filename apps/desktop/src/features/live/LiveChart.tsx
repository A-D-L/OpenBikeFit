import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { linePath, makeScale, ticks, type Box } from "../../shared/chart/series";
import { type Curve, CURVE_NAMES, CURVES } from "./angles";
import { liveValue, type LiveSummary } from "./summary";

const HEIGHT = 130;
const DEFAULT_WIDTH = 900;

export interface CurveSeries {
  ts: number[];
  values: (number | null)[];
}

/** The width given by the layout: drawn at its real size, the text stays readable. */
function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(DEFAULT_WIDTH);
  useEffect(() => {
    const element = ref.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry && entry.contentRect.width > 0) setWidth(Math.round(entry.contentRect.width));
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, []);
  return { ref, width };
}

/** One angle over the last seconds, under the video. */
export function LiveChart({
  curve,
  onCurve,
  series,
  summary,
}: {
  curve: Curve;
  onCurve: (curve: Curve) => void;
  series: CurveSeries;
  summary: LiveSummary | null;
}) {
  const { t } = useTranslation();
  const { ref, width } = useWidth();
  const finding = liveValue(summary, CURVES[curve]).finding;
  const band: [number, number] | null = finding ? [finding.low, finding.high] : null;
  const box: Box = { width, height: HEIGHT, left: 40, top: 8, bottom: 8 };
  const scale = makeScale(series.ts, series.values, band, box, 20);
  return (
    <section className="card stack tight" data-testid="live-chart">
      <div className="row spread">
        <strong>{t("live.chart", { angle: t(`live.curve.${curve}`) })}</strong>
        <div className="pills" role="group" aria-label={t("live.curves")}>
          {CURVE_NAMES.map((c) => (
            <button
              key={c}
              aria-pressed={c === curve}
              onClick={(e) => {
                onCurve(c);
                e.currentTarget.blur(); // Space must still start the recording
              }}
            >
              {t(`live.curve.${c}`)}
            </button>
          ))}
        </div>
      </div>
      <div ref={ref}>
        <svg
          viewBox={`0 0 ${String(width)} ${String(HEIGHT)}`}
          className="chart"
          role="img"
          aria-label={t("live.chart", { angle: t(`live.curve.${curve}`) })}
        >
          {band && (
            <rect
              className="chart-band"
              x={box.left}
              width={width - box.left}
              y={scale.y(band[1])}
              height={scale.y(band[0]) - scale.y(band[1])}
            />
          )}
          {(series.ts.length ? ticks(scale, 3) : []).map((v) => (
            <text key={v} className="chart-label" x={box.left - 6} y={scale.y(v) + 4} textAnchor="end">
              {v}°
            </text>
          ))}
          <path className="chart-line" d={linePath(series.ts, series.values, scale)} />
        </svg>
      </div>
    </section>
  );
}
