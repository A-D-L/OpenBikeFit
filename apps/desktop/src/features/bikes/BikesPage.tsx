import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useEngine } from "../../shared/api/context";
import type { BikeOut, SessionListItem } from "../../shared/api/types";
import { formatDate } from "../../shared/format";
import { QueryState } from "../../shared/ui/QueryState";

function BikeCard({ bike, analyses }: { bike: BikeOut; analyses: SessionListItem[] }) {
  const { t } = useTranslation();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const remove = useMutation({
    mutationFn: () => engine.deleteBike(bike.id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["bikes"] });
      await queryClient.invalidateQueries({ queryKey: ["sessions"] });
    },
  });
  const latest = analyses[0]; // newest first
  return (
    <section className="card stack" data-testid={`bike-${bike.id}`}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2>{bike.name}</h2>
        <button
          className="danger"
          onClick={() => {
            if (window.confirm(t("bikes.confirmDelete"))) remove.mutate();
          }}
        >
          {t("bikes.delete")}
        </button>
      </div>
      <p className="muted">
        {t("bikes.count", { count: analyses.length })}
        {latest && ` · ${t("bikes.latest", { date: formatDate(latest.session.created_at) })}`}
      </p>
      <div>
        <Link to={`/bikes/${bike.id}`}>{t("bikes.open")}</Link>
      </div>
    </section>
  );
}

export function BikesPage() {
  const { t } = useTranslation();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const bikes = useQuery({ queryKey: ["bikes"], queryFn: engine.bikes });
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: engine.sessions });
  const [name, setName] = useState("");
  const create = useMutation({
    mutationFn: () => engine.createBike(name),
    onSuccess: async () => {
      setName("");
      await queryClient.invalidateQueries({ queryKey: ["bikes"] });
    },
  });

  return (
    <div className="stack">
      <h1>{t("bikes.title")}</h1>
      <p className="muted">{t("bikes.intro")}</p>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate();
        }}
      >
        <input
          aria-label={t("bikes.name")}
          placeholder={t("bikes.name")}
          value={name}
          onChange={(e) => {
            setName(e.target.value);
          }}
          required
        />
        <button className="primary" type="submit" disabled={name.trim() === ""}>
          {t("bikes.add")}
        </button>
      </form>
      {create.error && (
        <p className="error" role="alert">
          {t("common.error", { message: create.error.message })}
        </p>
      )}
      <QueryState query={bikes}>
        {(list) =>
          list.length === 0 ? (
            <p className="muted">{t("bikes.empty")}</p>
          ) : (
            <div className="stack">
              {list.map((bike) => (
                <BikeCard
                  key={bike.id}
                  bike={bike}
                  analyses={(sessions.data ?? []).filter((s) => s.bike?.id === bike.id)}
                />
              ))}
            </div>
          )
        }
      </QueryState>
    </div>
  );
}
