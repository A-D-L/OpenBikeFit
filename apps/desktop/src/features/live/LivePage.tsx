import { useMutation, useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { useEngine } from "../../shared/api/context";
import type { LiveStatusOut } from "../../shared/api/types";
import { subscribeEvents, subscribePreview, type PreviewFrame } from "../../shared/api/ws";
import { drawSkeleton, fitContain, jointAngle, KP, toPoint } from "../../shared/overlay/skeleton";
import { BikeMode } from "./BikeMode";
import { FramingVote, type FramingIssue } from "./framing";
import { LiveSummaryView } from "./LiveSummaryView";
import { PhonePairing, usePairing } from "./PhonePairing";
import { RollingSeries, type LiveSummary } from "./summary";

const SPARK_REFRESH_MS = 200;
const DEFAULT_PROFILE = "road-endurance";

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
  const [profileId, setProfileId] = useState(DEFAULT_PROFILE);
  const [framing, setFraming] = useState<FramingIssue[] | null>(null);
  const [summary, setSummary] = useState<LiveSummary | null>(null);
  const [spark, setSpark] = useState<{ ts: number[]; values: (number | null)[] }>({
    ts: [],
    values: [],
  });
  const [bikeMode, setBikeMode] = useState(false);
  const exitBikeMode = useCallback(() => {
    setBikeMode(false);
  }, []);
  const profiles = useQuery({ queryKey: ["profiles"], queryFn: engine.profiles });

  const start = useMutation({
    mutationFn: () => engine.liveStart({ source, profile_id: profileId }),
    onSuccess: (st) => {
      setSummary(null);
      setStatus(st);
    },
  });
  const stop = useMutation({ mutationFn: engine.liveStop, onSuccess: setStatus });
  const pairing = usePairing();
  const phoneReady = pairing.data?.state === "connected";

  useEffect(() => {
    if (!status?.running) return;
    let bitmapBusy = false;
    const vote = new FramingVote();
    const series = new RollingSeries();
    let lastSpark = 0;
    const events = subscribeEvents(engine.info, (event) => {
      if (event.type === "live.summary") setSummary(event.payload);
    });
    const sub = subscribePreview(engine.info, (frame) => {
      series.push(frame.header.ts_source, liveKneeFlexion(frame));
      const now = performance.now();
      if (now - lastSpark >= SPARK_REFRESH_MS) {
        lastSpark = now;
        setSpark({ ts: [...series.ts], values: [...series.values] });
      }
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
      events.close();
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
      <header className="page-header">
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
          <label className="inline">
            {t("live.profile")}
            <select
              value={profileId}
              disabled={running}
              onChange={(e) => {
                setProfileId(e.target.value);
              }}
            >
              {(profiles.data?.length
                ? profiles.data
                : [{ id: DEFAULT_PROFILE, name: DEFAULT_PROFILE }]
              ).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          {running ? (
            <>
              <button
                className="primary"
                onClick={() => {
                  setBikeMode(true);
                }}
              >
                {t("live.bikeMode")}
              </button>
              <button
                onClick={() => {
                  stop.mutate();
                }}
              >
                {t("live.stop")}
              </button>
            </>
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
        </div>
      </header>
      {(start.error ?? stop.error) && (
        <p className="error" role="alert">
          {t("common.error", { message: (start.error ?? stop.error)?.message })}
        </p>
      )}
      {source === "phone" && <PhonePairing />}
      <div className="live-grid">
        <div className="stack">
          <div className="stage">
            <canvas ref={canvasRef} />
          </div>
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
        </div>
        <LiveSummaryView summary={running ? summary : null} spark={spark} />
      </div>
      {bikeMode && running && <BikeMode summary={summary} onExit={exitBikeMode} />}
    </div>
  );
}
