import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";

import { ApiError } from "../../shared/api/client";
import { useEngine } from "../../shared/api/context";
import type { LiveStatusOut } from "../../shared/api/types";
import { subscribeEvents, subscribePreview, type PreviewFrame } from "../../shared/api/ws";
import { drawSkeleton, fitContain, jointAngle, KP, toPoint } from "../../shared/overlay/skeleton";
import { defaultBikeId } from "../bikes/bikes";
import { BikeSelect } from "../bikes/BikeSelect";
import { BikeMode } from "./BikeMode";
import { FramingVote, type FramingIssue } from "./framing";
import { LiveSummaryView } from "./LiveSummaryView";
import { PhonePairing, usePairing } from "./PhonePairing";
import {
  isActive,
  loadStartDelay,
  RECORD_DURATION_S,
  saveStartDelay,
  START_DELAY_OPTIONS,
  useRecording,
} from "./recording";
import { RecordingPanel } from "./RecordingPanel";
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
  const queryClient = useQueryClient();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [source, setSource] = useState<Source>("webcam:0");
  const sourceTouched = useRef(false); // the rider chose a source: keep it for this visit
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
  const bikes = useQuery({ queryKey: ["bikes"], queryFn: engine.bikes });
  const [view, setView] = useState<"left" | "right">("left");
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: engine.sessions });
  const [params] = useSearchParams();
  const [pickedBike, setPickedBike] = useState<string | null>(null);
  const bikeId =
    pickedBike ?? defaultBikeId(bikes.data ?? [], sessions.data ?? [], params.get("bike"));
  const [startDelay, setStartDelay] = useState(loadStartDelay);

  const start = useMutation({
    mutationFn: () => engine.liveStart({ source, profile_id: profileId }),
    onSuccess: (st) => {
      setSummary(null);
      setStatus(st);
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === "phone_not_connected") {
        void queryClient.invalidateQueries({ queryKey: ["pairing"] });
      }
    },
  });
  const stop = useMutation({ mutationFn: engine.liveStop, onSuccess: setStatus });
  const pairing = usePairing();
  const pairingState = pairing.data?.state;
  const phoneReady = pairingState === "connected";
  const running = status?.running ?? false;

  // A phone already paired stays the camera: coming back to this screen must not fall back to
  // the webcam (issue #44), unless the rider picked another source.
  useEffect(() => {
    if (!sourceTouched.current && !running && pairingState === "connected") setSource("phone");
  }, [pairingState, running]);

  // The phone is gone during live mode: stop explicitly (keeps a long enough recording).
  useEffect(() => {
    if (source !== "phone" || !running || pairingState === undefined) return;
    if (pairingState === "connected") return;
    void engine.liveStop().then(setStatus, () => undefined);
  }, [engine, source, running, pairingState]);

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

  const rec = useRecording(running);
  const recordBody = (autoStart: boolean, delayS = startDelay) => ({
    auto_start: autoStart,
    duration_s: RECORD_DURATION_S,
    delay_s: delayS,
    view,
    side: view,
    profile_id: profileId,
    bike_id: bikeId === "" ? null : bikeId,
  });
  const recState = rec.recording?.state;
  const liveError = start.error ?? stop.error ?? rec.error;
  const actions = {
    onArm: () => {
      rec.arm.mutate(recordBody(true));
    },
    onStartNow: () => {
      void rec.restart(recordBody(false, 0)); // skips both the delay and the cadence wait
    },
    onStop: () => {
      rec.stop.mutate();
    },
    onRestart: () => {
      void rec.restart(recordBody(true)); // with the delay: whoever pressed is rarely on the bike
    },
    onCancel: () => {
      rec.cancel.mutate();
    },
  };
  // Space: record, or stop and start again, without reaching for the mouse (maquette Recording);
  // during the start delay it cancels.
  const onSpace = useRef(actions);
  useEffect(() => {
    onSpace.current = actions;
  });
  useEffect(() => {
    if (!running) return;
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (e.key !== " " || target?.closest("input, select, textarea, button")) return;
      e.preventDefault();
      if (recState === "countdown") onSpace.current.onCancel();
      else if (isActive(recState)) onSpace.current.onRestart();
      else onSpace.current.onArm();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [running, recState]);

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
                sourceTouched.current = true;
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
          <label className="inline">
            {t("recording.view")}
            <select
              value={view}
              disabled={isActive(recState)}
              onChange={(e) => {
                setView(e.target.value as "left" | "right");
              }}
            >
              <option value="left">{t("analyze.left")}</option>
              <option value="right">{t("analyze.right")}</option>
            </select>
          </label>
          <label className="inline">
            {t("analysis.bike")}
            <BikeSelect
              bikes={bikes.data ?? []}
              value={bikeId}
              disabled={isActive(recState)}
              onChange={setPickedBike}
            />
          </label>
          <label className="inline">
            {t("recording.delay")}
            <select
              value={startDelay}
              disabled={isActive(recState)}
              onChange={(e) => {
                const seconds = Number(e.target.value);
                setStartDelay(seconds);
                saveStartDelay(seconds);
                e.currentTarget.blur(); // so that the next Space press arms the recording
              }}
            >
              {START_DELAY_OPTIONS.map((seconds) => (
                <option key={seconds} value={seconds}>
                  {seconds === 0
                    ? t("recording.delayNone")
                    : t("recording.delayOption", { seconds })}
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
      {liveError && (
        <p className="error" role="alert">
          {liveError instanceof ApiError && liveError.code === "phone_not_connected"
            ? t("pairing.notConnected")
            : t("common.error", { message: liveError.message })}
        </p>
      )}
      {running && (
        <RecordingPanel
          recording={rec.recording}
          job={rec.job}
          actions={actions}
          startDelay={startDelay}
        />
      )}
      {source === "phone" && <PhonePairing locked={isActive(recState)} />}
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
      {bikeMode && running && (
        <BikeMode
          summary={summary}
          recording={rec.recording}
          onExit={exitBikeMode}
          onCancel={actions.onCancel}
        />
      )}
    </div>
  );
}
