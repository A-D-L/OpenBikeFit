import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useEngine } from "../../shared/api/context";
import type { PairingOut } from "../../shared/api/types";

/** States during which the engine is still working on the pairing (poll them). */
const PENDING: PairingOut["state"][] = ["waiting", "connecting"];
const POLL_MS = 1000;
/** While a phone is connected: notice its loss within a couple of seconds (issue #44). */
export const CONNECTED_POLL_MS = 2000;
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
      className="qr"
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
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      if (state === undefined) return false;
      if (PENDING.includes(state)) return POLL_MS;
      return state === "connected" ? CONNECTED_POLL_MS : false;
    },
  });
}

type Motion = NonNullable<PairingOut["motion"]>;

/**
 * The phone's level, from its accelerometer (issue #46). Worded as a measurement: the analysis
 * may still overrule the phone, and drops it when the camera is calibrated.
 */
function PhoneLevel({ motion, roll }: { motion: Motion; roll: number | null | undefined }) {
  const { t } = useTranslation();
  let text: string;
  if (motion === "ok") {
    const deg = Math.round(Math.abs(roll ?? 0));
    text = deg === 0 ? t("pairing.motion.level") : t("pairing.motion.tilted", { roll: deg });
  } else {
    text = t(`pairing.motion.${motion}`);
  }
  return (
    <p
      data-testid="pairing-motion"
      className={motion === "missing" ? "tone-warn caption" : "muted caption"}
    >
      {text}
    </p>
  );
}

/** A phone that was linked and is gone, as opposed to a first connection that never worked. */
export function phoneLost(data: PairingOut | undefined): boolean {
  if (data?.state === "closed") return data.error === "phone_disconnected";
  // Width is only known once video has arrived: the link worked, then broke.
  return data?.state === "failed" && data.error === "connection_failed" && data.width != null;
}

/** ``locked``: a recording is under way, the phone must not be disconnected. */
export function PhonePairing({ locked = false }: { locked?: boolean }) {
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
  if (state === "connected") {
    // Paired: one line is enough, the room goes to the video and the measures (issue #73).
    return (
      <section className="card phone-line" aria-live="polite" data-testid="pairing">
        <div className="row spread">
          <span>
            <strong>
              <span className="tone-ok" aria-hidden="true">
                ●
              </span>{" "}
              {t("pairing.connected")}
            </strong>
            {data?.width != null && data.height != null && (
              <span className="muted caption phone-received" data-testid="pairing-received">
                {t("pairing.received", {
                  width: data.width,
                  height: data.height,
                  fps: data.fps != null ? Math.round(data.fps) : "…",
                })}
              </span>
            )}
          </span>
          <button
            aria-label={t("pairing.stop")}
            disabled={locked || stop.isPending}
            title={locked ? t("pairing.lockedHint") : undefined}
            onClick={() => {
              if (window.confirm(t("pairing.confirmStop"))) stop.mutate();
            }}
          >
            {t("pairing.stopShort")}
          </button>
        </div>
        {data?.motion != null && <PhoneLevel motion={data.motion} roll={data.roll_deg} />}
        {data?.fps != null && data.fps < MIN_FPS && (
          <p className="error" role="alert">
            {t("pairing.slow", { min: MIN_FPS })}
          </p>
        )}
        {stop.error && (
          <p className="error" role="alert">
            {t("common.error", { message: stop.error.message })}
          </p>
        )}
      </section>
    );
  }
  return (
    <section className="card stack" aria-live="polite" data-testid="pairing">
      <h2>{t("pairing.title")}</h2>
      <p>{t(`pairing.state.${state}`)}</p>
      {pending && data?.qr && (
        <div className="qr-row">
          <QrCode rows={data.qr} label={t("pairing.qrLabel")} />
          <ol className="muted caption">
            <li>{t("pairing.step1")}</li>
            <li>{t("pairing.step2")}</li>
            <li>{t("pairing.step3")}</li>
          </ol>
        </div>
      )}
      {pending && <p className="muted caption">{t("pairing.firewall")}</p>}
      {state === "idle" && <p className="muted">{t("pairing.privacy")}</p>}
      {state === "failed" && data?.error === "relay_unreachable" && (
        <p className="error" role="alert">
          {t("pairing.relayUnreachable")}
        </p>
      )}
      {phoneLost(data) && (
        <p className="error" role="alert">
          {t("pairing.lost")}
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
        {pending ? (
          <button
            onClick={() => {
              stop.mutate();
            }}
          >
            {t("pairing.cancel")}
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
