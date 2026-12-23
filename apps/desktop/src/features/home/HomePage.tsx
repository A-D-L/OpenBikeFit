import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link, Navigate } from "react-router";

import { useEngine } from "../../shared/api/context";
import type { BikeOut, SessionListItem } from "../../shared/api/types";
import { formatDate, formatProviders } from "../../shared/format";
import { QueryState } from "../../shared/ui/QueryState";
import { usePairing } from "../live/PhonePairing";
import { welcomed } from "../welcome/welcome";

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

export function HomePage() {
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
      </header>
      <div className="start-grid">
        {(["live", "file"] as const).map((kind) => (
          <Link key={kind} className="card start-card" to={`/analyses/${kind}`}>
            <strong>{t(`home.start.${kind}`)}</strong>
            <span className="muted">{t(`home.start.${kind}Help`)}</span>
          </Link>
        ))}
      </div>
      <div className="home-grid">
        <QueryState query={sessions}>
          {(list) => <BikesCard bikes={bikes.data ?? []} sessions={list} />}
        </QueryState>
        <ReadyCard />
      </div>
    </div>
  );
}
