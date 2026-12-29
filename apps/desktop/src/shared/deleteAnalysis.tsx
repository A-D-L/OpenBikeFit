// Deleting an analysis, from the list, a bike or its own report (issue #70).
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useEngine } from "./api/context";

/** Refresh every list an analysis appears in. */
export function useRefreshLists(): () => Promise<void> {
  const queryClient = useQueryClient();
  return async () => {
    for (const key of ["sessions", "bikes", "bike-analyses", "storage"]) {
      await queryClient.invalidateQueries({ queryKey: [key] });
    }
  };
}

export function useDeleteAnalysis(onDeleted?: () => unknown) {
  const { t } = useTranslation();
  const engine = useEngine();
  const refresh = useRefreshLists();
  const remove = useMutation({
    mutationFn: (id: string) => engine.deleteSession(id),
    onSuccess: async () => {
      await onDeleted?.();
      await refresh();
    },
  });
  return {
    pending: remove.isPending,
    error: remove.error,
    ask: (id: string) => {
      if (window.confirm(t("session.confirmDelete"))) remove.mutate(id);
    },
  };
}

export function DeleteAnalysisButton({ id, title }: { id: string; title: string }) {
  const { t } = useTranslation();
  const remove = useDeleteAnalysis();
  return (
    <span className="delete-analysis">
      <button
        className="quiet-danger"
        aria-label={t("sessions.deleteNamed", { title })}
        disabled={remove.pending}
        onClick={() => {
          remove.ask(id);
        }}
      >
        {t("sessions.delete")}
      </button>
      {remove.error && (
        <span className="error" role="alert">
          {t("common.error", { message: remove.error.message })}
        </span>
      )}
    </span>
  );
}
