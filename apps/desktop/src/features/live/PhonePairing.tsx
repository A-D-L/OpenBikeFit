import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useEngine } from "../../shared/api/context";
import type { PairingOut } from "../../shared/api/types";

/** States during which the engine is still working on the pairing (poll them). */
const PENDING: PairingOut["state"][] = ["waiting", "connecting"];
const POLL_MS = 1000;
const QR_QUIET_ZONE = 4; // modules of white around the code, as the standard asks
/** Below this the analysis gives no advice (engine quality gate RECOMMENDATION_MIN_FPS). */
export const MIN_FPS = 20;

/** QR code drawn from the engine's modules: no image, no external library, nothing injected. */
export function QrCode({ rows, label }: { rows: string[]; label: string }) {
  const size = rows.length + 2 * QR_QUIET_ZONE;
  let path = "";
  rows.forEach((row, y) => {
    for (let x = 0; x < row.length; x++) {
      if (row.charAt(x) === "1") {
        path += `M${String(x + QR_QUIET_ZONE)} ${String(y + QR_QUIET_ZONE)}h1v1h-1z`;
      }
    }
  });
  return (
    <svg
      role="img"
      aria-label={label}
      viewBox={`0 0 ${String(size)} ${String(size)}`}
      width={240}
      height={240}
      shapeRendering="crispEdges"
      data-testid="pairing-qr"
    >
      <rect width={size} height={size} fill="#fff" />
      <path d={path} fill="#000" />
    </svg>
  );
}

export function usePairing() {
  const engine = useEngine();
  return useQuery({
    queryKey: ["pairing"],
    queryFn: engine.pairingStatus,
    refetchInterval: (query) =>
      query.state.data && PENDING.includes(query.state.data.state) ? POLL_MS : false,
  });
}

export function PhonePairing() {
  const { t } = useTranslation();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const pairing = usePairing();
  const update = (data: PairingOut) => {
    queryClient.setQueryData(["pairing"], data);
  };
  const start = useMutation({ mutationFn: engine.pairingStart, onSuccess: update });
  const stop = useMutation({ mutationFn: engine.pairingStop, onSuccess: update });

  const data = pairing.data;
  if (data?.error === "unavailable" && data.state === "idle") {
    return <p className="muted">{t("pairing.unavailable")}</p>;
  }
  const state = data?.state ?? "idle";
  const pending = PENDING.includes(state);
  return (
    <section className="card stack" aria-live="polite" data-testid="pairing">
      <h2>{t("pairing.title")}</h2>
      <p>{t(`pairing.state.${state}`)}</p>
      {state === "connected" && data?.width != null && data.height != null && (
        <p className="muted" data-testid="pairing-received">
          {t("pairing.received", {
            width: data.width,
            height: data.height,
            fps: data.fps != null ? Math.round(data.fps) : "…",
          })}
        </p>
      )}
      {state === "connected" && data?.fps != null && data.fps < MIN_FPS && (
        <p className="error" role="alert">
          {t("pairing.slow", { min: MIN_FPS })}
        </p>
      )}
      {pending && data?.qr && (
        <div className="row">
          <QrCode rows={data.qr} label={t("pairing.qrLabel")} />
          <ol className="muted">
            <li>{t("pairing.step1")}</li>
            <li>{t("pairing.step2")}</li>
            <li>{t("pairing.step3")}</li>
          </ol>
        </div>
      )}
      {pending && <p className="muted">{t("pairing.firewall")}</p>}
      {state === "idle" && <p className="muted">{t("pairing.privacy")}</p>}
      {state === "failed" && data?.error === "relay_unreachable" && (
        <p className="error" role="alert">
          {t("pairing.relayUnreachable")}
        </p>
      )}
      {(state === "failed" || state === "expired") && (
        <p className="muted">{t("pairing.fallback")}</p>
      )}
      {(start.error ?? stop.error) && (
        <p className="error" role="alert">
          {t("common.error", { message: (start.error ?? stop.error)?.message })}
        </p>
      )}
      <div className="row">
        {state === "connected" || pending ? (
          <button
            onClick={() => {
              stop.mutate();
            }}
          >
            {t("pairing.stop")}
          </button>
        ) : (
          <button
            className="primary"
            onClick={() => {
              start.mutate();
            }}
          >
            {state === "idle" ? t("pairing.start") : t("pairing.retry")}
          </button>
        )}
      </div>
    </section>
  );
}
