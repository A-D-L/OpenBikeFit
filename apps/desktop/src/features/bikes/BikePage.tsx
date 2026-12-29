import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router";

import { useEngine } from "../../shared/api/context";
import type { BikeAnalysisOut } from "../../shared/api/types";
import { DeleteAnalysisButton } from "../../shared/deleteAnalysis";
import { formatDate, formatNumber } from "../../shared/format";
import { QueryState } from "../../shared/ui/QueryState";
import { Badge } from "../../shared/ui/Badge";
import { useAnalysisTitle } from "../../shared/analysisTitle";
import { ComparisonView } from "./ComparisonView";
import { DeleteBike } from "./DeleteBike";

type Level = NonNullable<BikeAnalysisOut["quality_level"]>;
const LEVEL_TONE: Record<Level, "ok" | "warn" | "bad"> = { high: "ok", medium: "warn", low: "bad" };

function AnalysisCard({ item }: { item: BikeAnalysisOut }) {
  const { t } = useTranslation();
  const title = useAnalysisTitle();
  return (
    <section className="card stack" data-testid="bike-analysis">
      <div>
        <div className="card-head">
          <h2>
            <Link to={`/sessions/${item.session.id}`}>{title(item.session)}</Link>
          </h2>
          <DeleteAnalysisButton id={item.session.id} title={title(item.session)} />
        </div>
        <p className="muted">
          {[
            formatDate(item.session.created_at),
            item.views.map((v) => t(`analyze.${v}`)).join(" + "),
            item.knee_bdc_flexion == null
              ? null
              : `${t("metric.knee_bdc_flexion")} ${formatNumber(item.knee_bdc_flexion)}°`,
          ]
            .filter(Boolean)
            .join(" · ")}{" "}
          {item.quality_level && (
            <Badge
              tone={LEVEL_TONE[item.quality_level]}
              label={t(`quality.${item.quality_level}`)}
            />
          )}
        </p>
      </div>
      {item.comparison ? (
        <ComparisonView comparison={item.comparison} />
      ) : (
        <p className="muted">{t("analysis.first")}</p>
      )}
    </section>
  );
}

/** A bike and its analyses, newest first, each compared with the previous one (issue #41). */
export function BikePage() {
  const { t } = useTranslation();
  const { bikeId = "" } = useParams();
  const engine = useEngine();
  const navigate = useNavigate();
  const history = useQuery({
    queryKey: ["bike-analyses", bikeId],
    queryFn: () => engine.bikeAnalyses(bikeId),
  });

  return (
    <QueryState query={history}>
      {(h) => (
        <div className="stack">
          <header className="page-header">
            <h1>{h.bike.name}</h1>
            <p className="muted">{t("bikes.intro")}</p>
            <div className="row">
              <Link className="button primary" to={`/analyses/file?bike=${h.bike.id}`}>
                {t("bike.analyze")}
              </Link>
              <Link className="button" to={`/analyses/live?bike=${h.bike.id}`}>
                {t("bike.live")}
              </Link>
              <DeleteBike
                bike={h.bike}
                analyses={h.analyses.length}
                onDeleted={() => navigate("/bikes")}
              />
            </div>
          </header>
          {h.analyses.length === 0 ? (
            <p className="muted">{t("bike.empty")}</p>
          ) : (
            [...h.analyses]
              .reverse()
              .map((item) => <AnalysisCard key={item.session.id} item={item} />)
          )}
        </div>
      )}
    </QueryState>
  );
}
