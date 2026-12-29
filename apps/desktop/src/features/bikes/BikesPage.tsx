import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useEngine } from "../../shared/api/context";
import type { BikeOut, SessionListItem } from "../../shared/api/types";
import { formatDate } from "../../shared/format";
import { QueryState } from "../../shared/ui/QueryState";
import { DeleteBike } from "./DeleteBike";

function BikeCard({ bike, analyses }: { bike: BikeOut; analyses: SessionListItem[] }) {
  const { t } = useTranslation();
  const latest = analyses[0]; // newest first
  return (
    <section className="card stack" data-testid={`bike-${bike.id}`}>
      <h2>{bike.name}</h2>
      <p className="muted">
        {t("bikes.count", { count: analyses.length })}
        {latest && ` · ${t("bikes.latest", { date: formatDate(latest.session.created_at) })}`}
      </p>
      <div className="row spread">
        <Link to={`/bikes/${bike.id}`}>{t("bikes.open")}</Link>
        <DeleteBike bike={bike} analyses={analyses.length} />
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
            <div className="card-grid">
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
