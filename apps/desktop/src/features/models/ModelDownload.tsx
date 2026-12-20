import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useEngine } from "../../shared/api/context";
import type { ModelOut } from "../../shared/api/types";
import { formatBytes } from "../../shared/format";

const POLL_MS = 500;

/** Pose models; refreshed twice a second while one is downloading. */
export function useModels() {
  const engine = useEngine();
  return useQuery({
    queryKey: ["models"],
    queryFn: engine.models,
    refetchInterval: (q) => (q.state.data?.some((m) => m.installing) ? POLL_MS : false),
  });
}

/** Download button, progress and errors of one model (first launch and settings). */
export function ModelDownload({ model }: { model: ModelOut }) {
  const { t } = useTranslation();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const install = useMutation({
    mutationFn: () => engine.installModel(model.id),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["models"] }),
  });

  if (model.installed) {
    return <p className="tone-ok">✓ {t("models.installed", { id: model.id })}</p>;
  }
  if (model.installing || install.isPending) {
    const percent = Math.round((model.install_progress ?? 0) * 100);
    return (
      <div className="stack tight" data-testid="model-progress">
        <span>{t("models.downloading", { percent })}</span>
        <div
          className="progress"
          role="progressbar"
          aria-valuenow={percent}
          aria-valuemin={0}
          aria-valuemax={100}
        >
          <div style={{ width: `${String(percent)}%` }} />
        </div>
      </div>
    );
  }
  const error = install.error?.message ?? model.install_error;
  return (
    <div className="stack tight">
      {error && (
        <p className="error" role="alert">
          {t("models.failed", { message: error })}
        </p>
      )}
      <div className="row">
        <button
          className="primary"
          onClick={() => {
            install.mutate();
          }}
        >
          {error
            ? t("models.retry")
            : t("models.download", { size: formatBytes(model.download_bytes) })}
        </button>
      </div>
      <span className="muted caption">
        {t("models.why", { license: model.weights_license })}
      </span>
    </div>
  );
}
