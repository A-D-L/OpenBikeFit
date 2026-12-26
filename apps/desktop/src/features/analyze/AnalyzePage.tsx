import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useSearchParams } from "react-router";

import { useEngine } from "../../shared/api/context";
import { isTauri } from "../../shared/api/engine";
import type { AnalyzeRequest } from "../../shared/api/types";
import { formatNumber } from "../../shared/format";
import { SIDE_CHOICES, type SideChoice } from "../../shared/side";
import { Breadcrumb } from "../../shared/ui/Breadcrumb";
import { defaultBikeId } from "../bikes/bikes";
import { BikeSelect } from "../bikes/BikeSelect";
import { CalibrationPanel } from "../calibration/CalibrationPanel";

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
  const [view, setView] = useState<SideChoice>(() => {
    const asked = params.get("view");
    return asked === "left" || asked === "right" ? asked : "auto";
  });
  // The rider's choice, else the bike in the link, of the newest analysis, or the only one.
  const [pickedBike, setPickedBike] = useState<string | null>(null);
  const bikeId =
    pickedBike ?? defaultBikeId(bikes.data ?? [], sessions.data ?? [], params.get("bike"));
  const [calibrating, setCalibrating] = useState(false);
  const [profileId, setProfileId] = useState("road-endurance");
  const [scale, setScale] = useState("");
  const [keepVideo, setKeepVideo] = useState(true);

  const start = useMutation({
    mutationFn: (body: AnalyzeRequest) => engine.analyze(body),
    // The Analyse page follows it from here: the form is free for another video.
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["jobs"] });
      await navigate("/analyses");
    },
  });

  const submit = (e: { preventDefault: () => void }) => {
    e.preventDefault();
    start.mutate({
      video_path: videoPath,
      view,
      side: view === "auto" ? null : view,
      profile_id: profileId,
      mm_per_px: parseScale(scale),
      keep_video: keepVideo,
      session_id: sessionId,
      // Adding a view keeps the analysis's own bike: never send one with session_id.
      bike_id: sessionId === null && bikeId !== "" ? bikeId : null,
    });
  };

  return (
    <form className="stack" onSubmit={submit} style={{ maxWidth: 640 }}>
      <header className="page-header">
        <Breadcrumb here={t("analyze.title")} />
        <h1>{t("analyze.title")}</h1>
        <p className="muted">{t("analyze.intro")}</p>
      </header>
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
        {SIDE_CHOICES.map((side) => (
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
        <span className="muted caption">{t("analyze.autoHelp")}</span>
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
        <button className="primary" type="submit" disabled={start.isPending || videoPath === ""}>
          {t("analyze.start")}
        </button>
      </div>

      {start.error && (
        <p className="error" role="alert">
          {t("analyze.failed", { error: start.error.message })}
        </p>
      )}
    </form>
  );
}
