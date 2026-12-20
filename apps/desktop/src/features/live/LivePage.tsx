import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { useEngine } from "../../shared/api/context";
import type { LiveStatusOut } from "../../shared/api/types";
import { subscribePreview, type PreviewFrame } from "../../shared/api/ws";
import { formatNumber } from "../../shared/format";
import { drawSkeleton, fitContain, jointAngle, KP, toPoint } from "../../shared/overlay/skeleton";
import { FramingVote, type FramingIssue } from "./framing";
import { PhonePairing, usePairing } from "./PhonePairing";

type Source = "webcam:0" | "phone" | "synthetic";

/** Knee flexion of the filmed side, computed from the preview's points (indicative only). */
export function liveKneeFlexion(frame: PreviewFrame): number | null {
  const points = frame.header.points;
  if (!points) return null;
  const left = frame.header.side !== "right";
  const hip = toPoint(points[left ? KP.leftHip : KP.rightHip]);
  const knee = toPoint(points[left ? KP.leftKnee : KP.rightKnee]);
  const ankle = toPoint(points[left ? KP.leftAnkle : KP.rightAnkle]);
  const angle = jointAngle(hip, knee, ankle);
  return angle === null ? null : 180 - angle;
}

export function LivePage() {
  const { t } = useTranslation();
  const engine = useEngine();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [source, setSource] = useState<Source>("webcam:0");
  const [status, setStatus] = useState<LiveStatusOut | null>(null);
  const [knee, setKnee] = useState<number | null>(null);
  const [framing, setFraming] = useState<FramingIssue[] | null>(null);

  const start = useMutation({
    mutationFn: () => engine.liveStart({ source }),
    onSuccess: setStatus,
  });
  const stop = useMutation({ mutationFn: engine.liveStop, onSuccess: setStatus });
  const pairing = usePairing();
  const phoneReady = pairing.data?.state === "connected";

  useEffect(() => {
    if (!status?.running) return;
    let bitmapBusy = false;
    const vote = new FramingVote();
    const sub = subscribePreview(engine.info, (frame) => {
      setKnee(liveKneeFlexion(frame));
      const issues = vote.push(frame.header.framing ?? []);
      setFraming((prev) => (prev?.join() === issues.join() ? prev : issues));
      const canvas = canvasRef.current;
      if (!canvas || bitmapBusy) return; // drop frames rather than queue them
      bitmapBusy = true;
      void createImageBitmap(frame.jpeg)
        .then((bitmap) => {
          const ctx = canvas.getContext("2d");
          const rect = canvas.getBoundingClientRect();
          if (!ctx || rect.width === 0) return;
          canvas.width = Math.round(rect.width);
          canvas.height = Math.round(rect.height);
          const { header } = frame;
          const fit = fitContain(header.width, header.height, rect.width, rect.height);
          ctx.clearRect(0, 0, rect.width, rect.height);
          ctx.drawImage(
            bitmap,
            fit.offsetX,
            fit.offsetY,
            header.width * fit.scale,
            header.height * fit.scale,
          );
          bitmap.close();
          if (header.points) drawSkeleton(ctx, header.points, fit, header.side);
        })
        .finally(() => {
          bitmapBusy = false;
        });
    });
    return () => {
      sub.close();
    };
  }, [engine, status?.running]);

  // Stop the camera when leaving the screen.
  useEffect(
    () => () => {
      void engine.liveStop().catch(() => undefined);
    },
    [engine],
  );

  const running = status?.running ?? false;
  return (
    <div className="stack">
      <h1>{t("live.title")}</h1>
      <p className="muted">{t("live.indicative")}</p>
      <div className="row">
        <label className="inline">
          {t("live.source")}
          <select
            value={source}
            disabled={running}
            onChange={(e) => {
              setSource(e.target.value as Source);
            }}
          >
            <option value="webcam:0">{t("live.webcam")}</option>
            <option value="phone">{t("live.phone")}</option>
            <option value="synthetic">{t("live.synthetic")}</option>
          </select>
        </label>
        {running ? (
          <button
            onClick={() => {
              stop.mutate();
            }}
          >
            {t("live.stop")}
          </button>
        ) : (
          <button
            className="primary"
            disabled={source === "phone" && !phoneReady}
            onClick={() => {
              start.mutate();
            }}
          >
            {t("live.start")}
          </button>
        )}
        <span className="metric" aria-live="off">
          {formatNumber(knee)}
          <span className="unit">°</span>
        </span>
        <span className="muted">{t("metric.knee_bdc_flexion")}</span>
      </div>
      {(start.error ?? stop.error) && (
        <p className="error" role="alert">
          {t("common.error", { message: (start.error ?? stop.error)?.message })}
        </p>
      )}
      {source === "phone" && <PhonePairing />}
      {running && framing && (
        <section className="card" aria-live="polite" data-testid="framing">
          <h2>{t("framing.title")}</h2>
          {framing.length === 0 ? (
            <p className="badge ok">{t("framing.ok")}</p>
          ) : (
            <ul>
              {framing.map((issue) => (
                <li key={issue}>{t(`framing.${issue}`)}</li>
              ))}
            </ul>
          )}
        </section>
      )}
      <div className="stage">
        <canvas ref={canvasRef} />
      </div>
    </div>
  );
}
