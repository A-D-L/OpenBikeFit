import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";

import { ApiError } from "../../shared/api/client";
import { useEngine } from "../../shared/api/context";
import type { LiveStatusOut } from "../../shared/api/types";
import { subscribeEvents, subscribePreview } from "../../shared/api/ws";
import { drawSkeleton, fitContain } from "../../shared/overlay/skeleton";
import { SIDE_CHOICES, type SideChoice } from "../../shared/side";
import { Badge } from "../../shared/ui/Badge";
import { defaultBikeId } from "../bikes/bikes";
import { BikeSelect } from "../bikes/BikeSelect";
import { type Curve, CURVE_NAMES, liveAngles } from "./angles";
import { BikeMode } from "./BikeMode";
import { FramingVote, type FramingIssue } from "./framing";
import { type CurveSeries, LiveChart } from "./LiveChart";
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

const CHART_REFRESH_MS = 200;
const DEFAULT_PROFILE = "road-endurance";

type Source = "webcam:0" | "phone" | "synthetic";

const NO_SERIES: CurveSeries = { ts: [], values: [] };

const newSeries = (): Record<Curve, RollingSeries> => ({
  knee: new RollingSeries(),
  hip: new RollingSeries(),
  back: new RollingSeries(),
  ankle: new RollingSeries(),
});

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
  const [curve, setCurve] = useState<Curve>("knee");
  const [curves, setCurves] = useState<Partial<Record<Curve, CurveSeries>>>({});
  const [bikeMode, setBikeMode] = useState(false);
  const exitBikeMode = useCallback(() => {
    setBikeMode(false);
  }, []);
  const profiles = useQuery({ queryKey: ["profiles"], queryFn: engine.profiles });
  const bikes = useQuery({ queryKey: ["bikes"], queryFn: engine.bikes });
  const [view, setView] = useState<SideChoice>("auto");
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
    const series = newSeries();
    let lastChart = 0;
    const events = subscribeEvents(engine.info, (event) => {
      if (event.type === "live.summary") setSummary(event.payload);
    });
    const sub = subscribePreview(engine.info, (frame) => {
      const angles = liveAngles(frame);
      for (const c of CURVE_NAMES) series[c].push(frame.header.ts_source, angles[c]);
      const now = performance.now();
      if (now - lastChart >= CHART_REFRESH_MS) {
        lastChart = now;
        const copy = ({ ts, values }: RollingSeries) => ({ ts: [...ts], values: [...values] });
        setCurves({
          knee: copy(series.knee),
          hip: copy(series.hip),
          back: copy(series.back),
          ankle: copy(series.ankle),
        });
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
    side: view === "auto" ? null : view,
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

  const recorder = (
    <RecordingPanel
      recording={rec.recording}
      job={rec.job}
      actions={actions}
      startDelay={startDelay}
    />
  );
  // Ready to record: a button beside the settings. Then the panel needs room: over the measures.
  const recorderReady = recState === undefined || recState === "idle" || recState === "failed";

  return (
    <div className="stack live-page">
      <header className="live-head">
        <h1>{t("live.title")}</h1>
        <div className="field-grid">
          <label>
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
          <label>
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
          <label>
            {t("recording.view")}
            <select
              value={view}
              disabled={isActive(recState)}
              onChange={(e) => {
                setView(e.target.value as SideChoice);
              }}
            >
              {SIDE_CHOICES.map((side) => (
                <option key={side} value={side}>
                  {t(`analyze.${side}`)}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("analysis.bike")}
            <BikeSelect
              bikes={bikes.data ?? []}
              value={bikeId}
              disabled={isActive(recState)}
              onChange={setPickedBike}
            />
          </label>
          <label>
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
        </div>
        {running ? (
          <div className="live-actions">
            {recorderReady && recorder}
            <div className="row">
              <button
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
            </div>
          </div>
        ) : (
          <div className="live-actions">
            <button
              className="primary"
              disabled={source === "phone" && !phoneReady}
              onClick={() => {
                start.mutate();
              }}
            >
              {t("live.start")}
            </button>
          </div>
        )}
      </header>
      {liveError && (
        <p className="error" role="alert">
          {liveError instanceof ApiError && liveError.code === "phone_not_connected"
            ? t("pairing.notConnected")
            : t("common.error", { message: liveError.message })}
        </p>
      )}
      <div className="live-grid">
        <div className="stack">
          <div className="stage live-stage">
            <canvas ref={canvasRef} />
            {!running && (
              <p className="stage-note muted">
                {t(source === "phone" && !phoneReady ? "live.stagePhone" : "live.stageStart")}
              </p>
            )}
            {running && framing && (
              <div className="stage-framing" aria-live="polite" data-testid="framing">
                {framing.length === 0 ? (
                  <Badge tone="ok" label={t("framing.ok")} />
                ) : (
                  framing.map((issue) => (
                    <Badge key={issue} tone="warn" label={t(`framing.${issue}`)} />
                  ))
                )}
              </div>
            )}
          </div>
          <LiveChart
            curve={curve}
            onCurve={setCurve}
            series={(running ? curves[curve] : undefined) ?? NO_SERIES}
            summary={running ? summary : null}
          />
        </div>
        <aside className="stack" aria-label={t("live.side")}>
          {source === "phone" && <PhonePairing locked={isActive(recState)} />}
          {running && !recorderReady && recorder}
          <LiveSummaryView summary={running ? summary : null} started={running} />
          <p className="muted caption">{t("live.indicative")}</p>
        </aside>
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
