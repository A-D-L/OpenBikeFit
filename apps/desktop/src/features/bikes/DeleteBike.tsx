import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "../../shared/api/client";
import { useEngine } from "../../shared/api/context";
import type { BikeOut } from "../../shared/api/types";
import { useRefreshLists } from "../../shared/deleteAnalysis";

/** Deletes a bike with its analyses, or alone: the choice says what is lost (issue #70). */
export function DeleteBike({
  bike,
  analyses,
  onDeleted,
}: {
  bike: Pick<BikeOut, "id" | "name">;
  /** How many analyses the bike has. */
  analyses: number;
  onDeleted?: () => unknown;
}) {
  const { t } = useTranslation();
  const engine = useEngine();
  const refresh = useRefreshLists();
  const [asking, setAsking] = useState(false);
  const remove = useMutation({
    mutationFn: (withAnalyses: boolean) => engine.deleteBike(bike.id, withAnalyses),
    onSuccess: async () => {
      await onDeleted?.();
      await refresh();
    },
  });
  if (!asking) {
    return (
      <button
        className="danger"
        onClick={() => {
          setAsking(true);
        }}
      >
        {t("bikes.delete")}
      </button>
    );
  }
  return (
    <div className="card stack confirm-delete" role="group" aria-label={t("bikes.delete")}>
      <p>
        <strong>{t("bikes.askDelete", { name: bike.name })}</strong>{" "}
        {analyses > 0 && t("bikes.askDeleteHelp")}
      </p>
      <div className="row">
        <button
          className="danger"
          disabled={remove.isPending}
          onClick={() => {
            remove.mutate(analyses > 0);
          }}
        >
          {analyses > 0 ? t("bikes.deleteAll", { count: analyses }) : t("bikes.delete")}
        </button>
        {analyses > 0 && (
          <button
            disabled={remove.isPending}
            onClick={() => {
              remove.mutate(false);
            }}
          >
            {t("bikes.deleteOnly")}
          </button>
        )}
        <button
          onClick={() => {
            remove.reset();
            setAsking(false);
          }}
        >
          {t("common.cancel")}
        </button>
      </div>
      {remove.error && (
        <p className="error" role="alert">
          {remove.error instanceof ApiError && remove.error.code === "conflict"
            ? t("bikes.deleteBusy")
            : t("common.error", { message: remove.error.message })}
        </p>
      )}
    </div>
  );
}
