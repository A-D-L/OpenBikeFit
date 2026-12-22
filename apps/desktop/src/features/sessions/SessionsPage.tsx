import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link, Navigate } from "react-router";

import { useEngine } from "../../shared/api/context";
import type { BikeOut, SessionListItem } from "../../shared/api/types";
import { formatDate, formatNumber, formatProviders } from "../../shared/format";
import { QueryState } from "../../shared/ui/QueryState";
import { Badge } from "../../shared/ui/Badge";
import { useAnalysisTitle } from "../../shared/analysisTitle";
import { usePairing } from "../live/PhonePairing";
import { welcomed } from "../welcome/welcome";

type Level = NonNullable<SessionListItem["quality_level"]>;
const LEVEL_TONE: Record<Level, "ok" | "warn" | "bad"> = { high: "ok", medium: "warn", low: "bad" };

function contextLine(item: SessionListItem, fallback: string): string {
  return item.bike?.name ?? fallback;
}

function LatestCard({ item }: { item: SessionListItem }) {
  const { t } = useTranslation();
  const title = useAnalysisTitle();
  return (
    <section className="card stack" data-testid="latest">
      <div>
        <h2>{t("home.latest")}</h2>
        <p>
          <strong>{title(item.session)}</strong>
        </p>
        <p className="muted">
          {contextLine(item, t("home.noContext"))} · {formatDate(item.session.created_at)}
        </p>
      </div>
      <div className="tiles">
        <div>
          <span className="muted">{t("metric.knee_bdc_flexion")}</span>
          <span className="metric">
            {formatNumber(item.knee_bdc_flexion)}
            <span className="unit">°</span>
          </span>
        </div>
        <div>
          <span className="muted">{t("report.score")}</span>
          <span className="metric">
            {item.quality_score == null ? "–" : formatNumber(item.quality_score * 100)}
            <span className="unit">%</span>
          </span>
          {item.quality_level && (
            <Badge
              tone={LEVEL_TONE[item.quality_level]}
              label={t(`quality.${item.quality_level}`)}
            />
          )}
        </div>
      </div>
      {!item.can_recommend && <p className="muted">{t("home.noRecommendation")}</p>}
      <Link to={`/sessions/${item.session.id}`}>{t("home.openReport")}</Link>
    </section>
  );
}

/** The analysis went back to the CPU after a GPU failure: say so, offer to try the GPU again. */
function GpuFallbackNotice() {
  const { t } = useTranslation();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const acceleration = useQuery({ queryKey: ["acceleration"], queryFn: engine.acceleration });
  const retry = useMutation({
    mutationFn: engine.retryGpu,
    onSuccess: (data) => queryClient.setQueryData(["acceleration"], data),
  });
  const degraded = acceleration.data?.degraded;
  if (degraded == null) return null;
  return (
    <li data-testid="gpu-fallback">
      <span className="muted">{t(`home.gpuFallback.${degraded}`)}</span>{" "}
      <button
        onClick={() => {
          retry.mutate();
        }}
        disabled={retry.isPending}
      >
        {t("home.gpuFallback.retry")}
      </button>
    </li>
  );
}

function ReadyCard() {
  const { t } = useTranslation();
  const engine = useEngine();
  const version = useQuery({ queryKey: ["version"], queryFn: engine.version });
  const pairing = usePairing();
  const phone =
    pairing.data?.error === "unavailable" && pairing.data.state === "idle"
      ? "unavailable"
      : (pairing.data?.state ?? "idle");
  return (
    <section className="card stack" data-testid="ready">
      <h2>{t("home.ready")}</h2>
      <ul className="facts">
        <li>
          <span className="muted">{t("home.engine", { version: version.data?.engine ?? "…" })}</span>
        </li>
        <li>
          <span className="muted">
            {t("home.acceleration", {
              providers: version.data ? formatProviders(version.data.providers) : "…",
            })}
          </span>
        </li>
        <GpuFallbackNotice />
        <li>
          <span className="muted">{t(`home.phone.${phone}`)}</span>
        </li>
      </ul>
      <div className="row">
        <Link className="button" to="/live">
          {t("home.live")}
        </Link>
      </div>
    </section>
  );
}

function BikesCard({ bikes, sessions }: { bikes: BikeOut[]; sessions: SessionListItem[] }) {
  const { t } = useTranslation();
  const lastByBike = new Map<string, string>();
  const countByBike = new Map<string, number>();
  for (const s of sessions) {
    const id = s.bike?.id;
    if (id === undefined) continue;
    if (!lastByBike.has(id)) lastByBike.set(id, s.session.created_at); // newest first
    countByBike.set(id, (countByBike.get(id) ?? 0) + 1);
  }
  return (
    <section className="card stack" data-testid="home-bikes">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2>{t("home.bikes")}</h2>
        <Link to="/bikes">{t("home.addBike")}</Link>
      </div>
      {bikes.length === 0 ? (
        <p className="muted">{t("home.noBike")}</p>
      ) : (
        <ul className="plain">
          {bikes.map((b) => {
            const last = lastByBike.get(b.id);
            return (
              <li key={b.id}>
                <Link to={`/bikes/${b.id}`}>
                  <strong>{b.name}</strong>
                </Link>
                <div className="muted">
                  {t("bikes.count", { count: countByBike.get(b.id) ?? 0 })}
                </div>
                <div className="muted caption">
                  {t("home.lastMeasure", {
                    date: last ? formatDate(last) : t("home.never"),
                  })}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function SessionRow({ item }: { item: SessionListItem }) {
  const { t } = useTranslation();
  const title = useAnalysisTitle();
  const views = item.views.map((v) => t(`home.views.${v}`)).join(" ");
  return (
    <li className="session-row">
      <Link to={`/sessions/${item.session.id}`} className="session-link">
        <span>
          <strong>{title(item.session)}</strong>
          <span className="muted"> · {contextLine(item, t("home.noContext"))}</span>
          <span className="muted"> · {formatDate(item.session.created_at)}</span>
          {item.session.note && <span className="muted"> · {item.session.note}</span>}
        </span>
        <span className="row">
          <span
            className="badge neutral"
            aria-label={t("home.viewsLabel", { views: item.views.join(", ") })}
          >
            {views}
          </span>
          {item.knee_bdc_flexion != null && (
            <span className="metric-sm">{formatNumber(item.knee_bdc_flexion)}°</span>
          )}
          {item.quality_level && (
            <Badge
              tone={LEVEL_TONE[item.quality_level]}
              label={t(`quality.${item.quality_level}`)}
            />
          )}
          <span className="muted">{t("sessions.open")} →</span>
        </span>
      </Link>
    </li>
  );
}

export function SessionsPage() {
  const { t } = useTranslation();
  const engine = useEngine();
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: engine.sessions });
  const bikes = useQuery({ queryKey: ["bikes"], queryFn: engine.bikes });

  // First launch: nothing measured, no bike, welcome screen never left.
  if (sessions.data?.length === 0 && bikes.data?.length === 0 && !welcomed()) {
    return <Navigate to="/welcome" replace />;
  }

  return (
    <div className="stack">
      <header className="page-header">
        <h1>{t("home.title")}</h1>
        <p className="muted">{t("home.intro")}</p>
        <div className="row">
          <Link className="button primary" to="/analyze">
            {t("home.import")}
          </Link>
          <Link className="button" to="/live">
            {t("home.live")}
          </Link>
        </div>
      </header>
      <QueryState query={sessions}>
        {(list) => {
          const latest = list.find((s) => s.quality_level != null);
          return (
            <>
              <div className="home-grid">
                {latest ? (
                  <LatestCard item={latest} />
                ) : (
                  <section className="card">
                    <p className="muted">{t("sessions.empty")}</p>
                  </section>
                )}
                <ReadyCard />
              </div>
              <BikesCard bikes={bikes.data ?? []} sessions={list} />
              {list.length > 0 && (
                <section className="stack">
                  <h2>{t("home.sessions")}</h2>
                  <ul className="plain card session-list">
                    {list.map((s) => (
                      <SessionRow key={s.session.id} item={s} />
                    ))}
                  </ul>
                </section>
              )}
            </>
          );
        }}
      </QueryState>
    </div>
  );
}
