import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useEngine } from "../../shared/api/context";
import type { AnglesOut } from "../../shared/api/types";
import { linePath, makeScale, ticks, type Box } from "../../shared/chart/series";

const BOX: Box = { width: 900, height: 220, left: 44, top: 10, bottom: 10 };
const BDC_RADIUS = 4;

export function KneeChartView({
  angles,
  band,
}: {
  angles: AnglesOut;
  band: [number, number] | null;
}) {
  const { t } = useTranslation();
  const values = angles.knee_flexion;
  const scale = makeScale(angles.ts, values, band, BOX);
  return (
    <svg
      viewBox={`0 0 ${String(BOX.width)} ${String(BOX.height)}`}
      className="chart"
      role="img"
      aria-label={t("report.chartLabel")}
      data-testid="knee-chart"
    >
      {band && (
        <rect
          className="chart-band"
          x={BOX.left}
          width={BOX.width - BOX.left}
          y={scale.y(band[1])}
          height={scale.y(band[0]) - scale.y(band[1])}
        />
      )}
      {ticks(scale).map((v) => (
        <g key={v}>
          <line className="chart-grid" x1={BOX.left} x2={BOX.width} y1={scale.y(v)} y2={scale.y(v)} />
          <text className="chart-label" x={BOX.left - 6} y={scale.y(v) + 4} textAnchor="end">
            {v}°
          </text>
        </g>
      ))}
      <path className="chart-line" d={linePath(angles.ts, values, scale)} />
      {angles.bdc_indices.map((i) => {
        const t0 = angles.ts[i];
        const v = values[i];
        if (t0 === undefined || v == null) return null;
        return (
          <circle
            key={i}
            className="chart-point"
            cx={scale.x(t0)}
            cy={scale.y(v)}
            r={BDC_RADIUS}
            data-testid="bdc-point"
          />
        );
      })}
    </svg>
  );
}

export function KneeChart({
  captureId,
  band,
}: {
  captureId: string;
  band: [number, number] | null;
}) {
  const { t } = useTranslation();
  const engine = useEngine();
  const angles = useQuery({
    queryKey: ["angles", captureId],
    queryFn: () => engine.angles(captureId),
    staleTime: Number.POSITIVE_INFINITY,
  });
  return (
    <section className="card">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2>{t("report.chartTitle")}</h2>
        <span className="muted caption">{t("report.chartLegend")}</span>
      </div>
      {angles.data ? (
        <KneeChartView angles={angles.data} band={band} />
      ) : (
        <p className="muted">{angles.isError ? t("report.chartEmpty") : t("common.loading")}</p>
      )}
    </section>
  );
}
