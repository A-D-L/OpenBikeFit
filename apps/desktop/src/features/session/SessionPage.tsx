import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router";

import { useEngine } from "../../shared/api/context";
import type { CaptureOut, RevisionOut } from "../../shared/api/types";
import { formatDate, formatNumber } from "../../shared/format";
import { QueryState } from "../../shared/ui/QueryState";
import { CalibrationPanel } from "../calibration/CalibrationPanel";
import { AnalysisPanel } from "./AnalysisPanel";
import { DifferenceList } from "./DifferenceList";
import { VideoOverlay } from "./VideoOverlay";

/** Save a JSON document as a file (browser download; works in the Tauri webview too). */
export function downloadJson(filename: string, data: unknown): void {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 0);
}

function RevisionCard({ revision }: { revision: RevisionOut }) {
  const { t } = useTranslation();
  const settings = Object.entries(revision.settings);
  return (
    <section className="card">
      <h2>{t("session.settingsTitle")}</h2>
      {settings.length === 0 ? (
        <p className="muted">{t("session.noSettings")}</p>
      ) : (
        <p>
          {settings.map(([k, v]) => `${t(`settingKeys.${k}`)} ${formatNumber(v, 1)}`).join(" · ")}
        </p>
      )}
      <Link to={`/positions/${revision.position_id}`}>{t("bikes.history")}</Link>
    </section>
  );
}

function CaptureSection({ sessionId, capture }: { sessionId: string; capture: CaptureOut }) {
  const { t } = useTranslation();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const [calibrating, setCalibrating] = useState(false);
  const profiles = useQuery({ queryKey: ["profiles"], queryFn: engine.profiles });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["session", sessionId] });

  const deleteVideo = useMutation({
    mutationFn: () => engine.deleteVideo(capture.id),
    onSuccess: refresh,
  });
  const reanalyze = useMutation({
    mutationFn: (body: { profile_id?: string; mm_per_px?: number | null }) =>
      engine.reanalyze(capture.id, body),
    onSuccess: refresh,
  });

  return (
    <section className="stack" data-testid={`capture-${capture.id}`}>
      <h2>{t("session.viewTitle", { view: t(`analyze.${capture.view}`) })}</h2>
      {capture.has_video ? (
        <VideoOverlay capture={capture} />
      ) : (
        <p className="muted">{t("session.noVideo")}</p>
      )}
      <div className="row">
        {capture.has_video && (
          <button
            onClick={() => {
              setCalibrating((v) => !v);
            }}
          >
            {t("session.recalibrate")}
          </button>
        )}
        <label className="inline">
          {t("session.changeProfile")}
          <select
            defaultValue=""
            onChange={(e) => {
              if (e.target.value) reanalyze.mutate({ profile_id: e.target.value });
            }}
          >
            <option value="" disabled>
              …
            </option>
            {(profiles.data ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        {capture.has_video && (
          <button
            onClick={() => {
              deleteVideo.mutate();
            }}
          >
            {t("session.deleteVideo")}
          </button>
        )}
        {reanalyze.isPending && <span className="muted">{t("session.reanalyzing")}</span>}
      </div>
      {reanalyze.error && (
        <p className="error" role="alert">
          {t("common.error", { message: reanalyze.error.message })}
        </p>
      )}
      {calibrating && (
        <CalibrationPanel
          source={{ kind: "capture", id: capture.id }}
          onApply={(mmPerPx) => {
            setCalibrating(false);
            reanalyze.mutate({ mm_per_px: mmPerPx });
          }}
          onClose={() => {
            setCalibrating(false);
          }}
        />
      )}
      {capture.analysis ? (
        <AnalysisPanel analysis={capture.analysis} />
      ) : (
        <p className="muted">{t("session.noAnalysis")}</p>
      )}
    </section>
  );
}

export function SessionPage() {
  const { t } = useTranslation();
  const { sessionId = "" } = useParams();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const navigate = useNavigate();

  const detail = useQuery({
    queryKey: ["session", sessionId],
    queryFn: () => engine.session(sessionId),
  });
  const deleteSession = useMutation({
    mutationFn: () => engine.deleteSession(sessionId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["sessions"] });
      await navigate("/");
    },
  });
  const exportSession = useMutation({
    mutationFn: () => engine.exportSession(sessionId),
    onSuccess: (doc) => {
      downloadJson(`openbikefit-seance-${doc.detail.session.created_at.slice(0, 10)}.json`, doc);
    },
  });

  return (
    <QueryState query={detail}>
      {(data) => {
        const views = new Set(data.captures.map((c) => c.view));
        const otherSide = views.has("left") && !views.has("right") ? "right" : "left";
        const asymmetry = data.asymmetry ?? [];
        return (
          <div className="stack">
            <div className="row" style={{ justifyContent: "space-between" }}>
              <h1>{t("session.title", { date: formatDate(data.session.created_at) })}</h1>
              <div className="row">
                {!(views.has("left") && views.has("right")) && (
                  <Link
                    className="button"
                    to={`/analyze?session=${sessionId}&view=${otherSide}`}
                  >
                    {t("session.addSide")}
                  </Link>
                )}
                <button
                  onClick={() => {
                    exportSession.mutate();
                  }}
                >
                  {t("session.export")}
                </button>
                <button
                  className="danger"
                  onClick={() => {
                    if (window.confirm(t("session.confirmDelete"))) deleteSession.mutate();
                  }}
                >
                  {t("session.deleteSession")}
                </button>
              </div>
            </div>
            {data.revision && <RevisionCard revision={data.revision} />}
            {asymmetry.length > 0 && (
              <section className="card" data-testid="asymmetry">
                <h2>{t("asymmetry.title")}</h2>
                <p className="muted">{t("asymmetry.help")}</p>
                <DifferenceList differences={asymmetry} kind="asymmetry" />
              </section>
            )}
            {data.captures.map((capture) => (
              <CaptureSection key={capture.id} sessionId={sessionId} capture={capture} />
            ))}
          </div>
        );
      }}
    </QueryState>
  );
}
