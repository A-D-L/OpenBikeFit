import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useSearchParams } from "react-router";

import { useEngine } from "../../shared/api/context";
import { isTauri } from "../../shared/api/engine";
import type { AnalyzeRequest } from "../../shared/api/types";
import { formatNumber } from "../../shared/format";
import { isFinished } from "../../shared/jobs";
import { defaultBikeId } from "../bikes/bikes";
import { BikeSelect } from "../bikes/BikeSelect";
import { CalibrationPanel } from "../calibration/CalibrationPanel";

const JOB_POLL_MS = 400;
const VIDEO_EXTENSIONS = ["mp4", "mov", "m4v", "avi", "mkv", "webm"];

async function pickVideo(): Promise<string | null> {
  const { open } = await import("@tauri-apps/plugin-dialog");
  const chosen = await open({
    multiple: false,
    directory: false,
    filters: [{ name: "Vidéo", extensions: VIDEO_EXTENSIONS }],
  });
  return typeof chosen === "string" ? chosen : null;
}

/** Parse the optional scale field: a positive number, or null when empty or invalid. */
export function parseScale(text: string): number | null {
  const value = Number(text.replace(",", "."));
  return text.trim() !== "" && Number.isFinite(value) && value > 0 ? value : null;
}

export function AnalyzePage() {
  const { t } = useTranslation();
  const engine = useEngine();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const profiles = useQuery({ queryKey: ["profiles"], queryFn: engine.profiles });
  const bikes = useQuery({ queryKey: ["bikes"], queryFn: engine.bikes });
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: engine.sessions });
  const [params] = useSearchParams();
  const sessionId = params.get("session");

  const [videoPath, setVideoPath] = useState("");
  const [view, setView] = useState<"left" | "right">(
    params.get("view") === "right" ? "right" : "left",
  );
  // The rider's choice, else the bike in the link, of the newest analysis, or the only one.
  const [pickedBike, setPickedBike] = useState<string | null>(null);
  const bikeId =
    pickedBike ?? defaultBikeId(bikes.data ?? [], sessions.data ?? [], params.get("bike"));
  const [calibrating, setCalibrating] = useState(false);
  const [profileId, setProfileId] = useState("road-endurance");
  const [scale, setScale] = useState("");
  const [keepVideo, setKeepVideo] = useState(true);
  const [jobId, setJobId] = useState<string | null>(null);

  const start = useMutation({
    mutationFn: (body: AnalyzeRequest) => engine.analyze(body),
    onSuccess: (job) => {
      setJobId(job.id);
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
  const job = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => engine.job(jobId ?? ""),
    enabled: jobId !== null,
    refetchInterval: (q) => (isFinished(q.state.data?.status) ? false : JOB_POLL_MS),
  });

  useEffect(() => {
    const done = job.data;
    if (done?.status === "done" && done.session_id) {
      void queryClient.invalidateQueries({ queryKey: ["sessions"] });
      void navigate(`/sessions/${done.session_id}`);
    }
  }, [job.data, navigate, queryClient]);

  const submit = (e: { preventDefault: () => void }) => {
    e.preventDefault();
    start.mutate({
      video_path: videoPath,
      view,
      side: view,
      profile_id: profileId,
      mm_per_px: parseScale(scale),
      keep_video: keepVideo,
      session_id: sessionId,
      // Adding a view keeps the analysis's own bike: never send one with session_id.
      bike_id: sessionId === null && bikeId !== "" ? bikeId : null,
    });
  };

  const running = jobId !== null && !isFinished(job.data?.status);
  const percent = Math.round((job.data?.progress ?? 0) * 100);
  const error = start.error?.message ?? (job.data?.status === "failed" ? job.data.error : null);

  return (
    <form className="stack" onSubmit={submit} style={{ maxWidth: 640 }}>
      <h1>{t("analyze.title")}</h1>
      <p className="muted">{t("analyze.intro")}</p>
      {sessionId && <p className="card">{t("analyze.addingTo")}</p>}

      <label>
        {t("analyze.file")}
        <div className="row">
          <input
            style={{ flex: 1 }}
            value={videoPath}
            placeholder={t("analyze.pathPlaceholder")}
            onChange={(e) => {
              setVideoPath(e.target.value);
            }}
            required
          />
          {isTauri() && (
            <button
              type="button"
              onClick={() => {
                void pickVideo().then((p) => {
                  if (p) setVideoPath(p);
                });
              }}
            >
              {t("analyze.choose")}
            </button>
          )}
        </div>
      </label>

      <fieldset className="row" style={{ border: 0, padding: 0 }}>
        <legend className="muted">{t("analyze.view")}</legend>
        {(["left", "right"] as const).map((side) => (
          <label key={side} className="inline">
            <input
              type="radio"
              name="view"
              checked={view === side}
              onChange={() => {
                setView(side);
              }}
            />
            {t(`analyze.${side}`)}
          </label>
        ))}
      </fieldset>

      <label>
        {t("analyze.profile")}
        <select
          value={profileId}
          onChange={(e) => {
            setProfileId(e.target.value);
          }}
        >
          {(profiles.data ?? []).map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </label>

      {sessionId === null && (
        <label>
          {t("analysis.bike")}
          <BikeSelect bikes={bikes.data ?? []} value={bikeId} onChange={setPickedBike} />
          <span className="muted">{t("analysis.bikeHelp")}</span>
        </label>
      )}

      <label>
        {t("analyze.scale")}
        <input
          inputMode="decimal"
          value={scale}
          onChange={(e) => {
            setScale(e.target.value);
          }}
        />
        <span className="muted">{t("analyze.scaleHelp")}</span>
      </label>
      <div>
        <button
          type="button"
          disabled={videoPath === ""}
          onClick={() => {
            setCalibrating((v) => !v);
          }}
        >
          {t("analyze.calibrate")}
        </button>
      </div>
      {calibrating && (
        <CalibrationPanel
          source={{ kind: "file", path: videoPath }}
          onApply={(mmPerPx) => {
            setScale(formatNumber(mmPerPx, 4));
            setCalibrating(false);
          }}
          onClose={() => {
            setCalibrating(false);
          }}
        />
      )}

      <label className="inline">
        <input
          type="checkbox"
          checked={keepVideo}
          onChange={(e) => {
            setKeepVideo(e.target.checked);
          }}
        />
        {t("analyze.keepVideo")}
      </label>

      <div>
        <button className="primary" type="submit" disabled={running || videoPath === ""}>
          {t("analyze.start")}
        </button>
      </div>

      {running && (
        <div className="stack" aria-live="polite">
          <span>{t("analyze.running", { percent })}</span>
          <div className="progress">
            <div style={{ width: `${percent}%` }} />
          </div>
        </div>
      )}
      {error && (
        <p className="error" role="alert">
          {t("analyze.failed", { error })}
        </p>
      )}
    </form>
  );
}
