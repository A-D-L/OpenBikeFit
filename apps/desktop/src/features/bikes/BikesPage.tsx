import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useEngine } from "../../shared/api/context";
import type { BikeOut, PositionIn } from "../../shared/api/types";
import { QueryState } from "../../shared/ui/QueryState";

const KINDS = ["hoods", "drops", "aero", "tops"] as const;

function AddPosition({ bike }: { bike: BikeOut }) {
  const { t } = useTranslation();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<PositionIn["kind"]>("drops");
  const add = useMutation({
    mutationFn: () => engine.addPosition(bike.id, { name, kind }),
    onSuccess: async () => {
      setName("");
      await queryClient.invalidateQueries({ queryKey: ["bikes"] });
    },
  });
  return (
    <form
      className="row"
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate();
      }}
    >
      <input
        aria-label={t("bikes.positionName")}
        placeholder={t("bikes.positionName")}
        value={name}
        onChange={(e) => {
          setName(e.target.value);
        }}
        required
      />
      <select
        aria-label={t("bikes.kind")}
        value={kind}
        onChange={(e) => {
          setKind(e.target.value as PositionIn["kind"]);
        }}
      >
        {KINDS.map((k) => (
          <option key={k} value={k}>
            {t(`bikes.kinds.${k}`)}
          </option>
        ))}
      </select>
      <button type="submit" disabled={name.trim() === ""}>
        {t("bikes.addPosition")}
      </button>
    </form>
  );
}

function BikeCard({ bike }: { bike: BikeOut }) {
  const { t } = useTranslation();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const remove = useMutation({
    mutationFn: () => engine.deleteBike(bike.id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["bikes"] }),
  });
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
      <ul className="plain">
        {bike.positions.map((p) => (
          <li key={p.id} className="row" style={{ justifyContent: "space-between" }}>
            <span>
              {p.name} <span className="muted">· {t(`bikes.kinds.${p.kind}`)}</span>
            </span>
            <Link to={`/positions/${p.id}`}>{t("bikes.history")}</Link>
          </li>
        ))}
      </ul>
      <AddPosition bike={bike} />
    </section>
  );
}

export function BikesPage() {
  const { t } = useTranslation();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const bikes = useQuery({ queryKey: ["bikes"], queryFn: engine.bikes });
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
                <BikeCard key={bike.id} bike={bike} />
              ))}
            </div>
          )
        }
      </QueryState>
    </div>
  );
}
