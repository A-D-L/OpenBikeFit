import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router";

import { useAnalysisTitle } from "../../shared/analysisTitle";
import { useEngine } from "../../shared/api/context";
import type { CaptureOut, ProvenanceOut, SessionDetailOut } from "../../shared/api/types";
import { useDeleteAnalysis } from "../../shared/deleteAnalysis";
import { formatDate, formatSetting, formatStamp } from "../../shared/format";
import { DifferenceList } from "../../shared/ui/DifferenceList";
import { QueryState } from "../../shared/ui/QueryState";
import { BikeSelect } from "../bikes/BikeSelect";
import { ComparisonView, useSettingUnits } from "../bikes/ComparisonView";
import { SettingsForm } from "../bikes/SettingsForm";
import { CalibrationPanel } from "../calibration/CalibrationPanel";
import { AnalysisPanel } from "./AnalysisPanel";
import { KneeChart } from "./KneeChart";
import { VideoOverlay } from "./VideoOverlay";

const SHORT_SHA = 8;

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

/** Refresh everything that shows an analysis after the rider changed it. */
function useRefreshAnalysis(detail: SessionDetailOut) {
  const queryClient = useQueryClient();
  return async () => {
    await queryClient.invalidateQueries({ queryKey: ["session", detail.session.id] });
    await queryClient.invalidateQueries({ queryKey: ["sessions"] });
    await queryClient.invalidateQueries({ queryKey: ["bike-analyses"] });
  };
}

/** The title of the analysis, renamable; blank brings the default title back. */
function TitleHeader({ detail }: { detail: SessionDetailOut }) {
  const { t } = useTranslation();
  const engine = useEngine();
  const title = useAnalysisTitle();
  const refresh = useRefreshAnalysis(detail);
  const shown = title(detail.session);
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(shown);
  const rename = useMutation({
    mutationFn: () => {
      const cleaned = text.trim();
      const fallback = t("analysis.defaultTitle", {
        date: formatStamp(detail.session.created_at),
      });
      return engine.setSessionTitle(
        detail.session.id,
        cleaned === "" || cleaned === fallback ? null : cleaned,
      );
    },
    onSuccess: async () => {
      setEditing(false);
      await refresh();
    },
  });
  if (!editing) {
    return (
      <div className="row">
        <h1>{shown}</h1>
        <button
          onClick={() => {
            setText(shown);
            setEditing(true);
          }}
        >
          {t("analysis.rename")}
        </button>
      </div>
    );
  }
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        rename.mutate();
      }}
    >
      <label>
        {t("analysis.titleLabel")}
        <input
          value={text}
          maxLength={80}
          onChange={(e) => {
            setText(e.target.value);
          }}
        />
        <span className="muted">{t("analysis.titleHelp")}</span>
      </label>
      {rename.error && (
        <p className="error" role="alert">
          {t("common.error", { message: rename.error.message })}
        </p>
      )}
      <div className="row">
        <button className="primary" type="submit" disabled={rename.isPending}>
          {t("common.save")}
        </button>
        <button
          type="button"
          onClick={() => {
            setEditing(false);
          }}
        >
          {t("common.cancel")}
        </button>
      </div>
    </form>
  );
}

/** Which bike the analysis was made with, its settings that day, and its before / after. */
function BikeCard({ detail }: { detail: SessionDetailOut }) {
  const { t } = useTranslation();
  const engine = useEngine();
  const title = useAnalysisTitle();
  const refresh = useRefreshAnalysis(detail);
  const bikes = useQuery({ queryKey: ["bikes"], queryFn: engine.bikes });
  const keys = useQuery({ queryKey: ["bike-settings"], queryFn: engine.bikeSettings });
  const units = useSettingUnits();
  const [editing, setEditing] = useState(false);
  const { session } = detail;
  const assign = useMutation({
    mutationFn: (bikeId: string) =>
      engine.setSessionBike(session.id, bikeId === "" ? null : bikeId),
    onSuccess: refresh,
  });
  const settings = Object.entries(session.settings);
  const comparison = detail.comparison;
  return (
    <section className="card stack" data-testid="bike-settings">
      <h2>{t("analysis.bikeAndSettings")}</h2>
      <label>
        {t("analysis.bike")}
        <BikeSelect
          bikes={bikes.data ?? []}
          value={detail.bike?.id ?? ""}
          disabled={assign.isPending}
          onChange={(bikeId) => {
            assign.mutate(bikeId);
          }}
        />
      </label>
      {assign.error && (
        <p className="error" role="alert">
          {t("common.error", { message: assign.error.message })}
        </p>
      )}
      {editing && keys.data ? (
        <SettingsForm
          keys={keys.data}
          initial={session.settings}
          onSave={async (values) => {
            await engine.setSessionSettings(session.id, values);
            setEditing(false);
            await refresh();
          }}
          onCancel={() => {
            setEditing(false);
          }}
        />
      ) : (
        <>
          {settings.length === 0 ? (
            <p className="muted">{t("analysis.noSettings")}</p>
          ) : (
            <p>
              {settings
                .map(([k, v]) => `${t(`settingKeys.${k}`)} ${formatSetting(v, units[k])}`)
                .join(" · ")}
            </p>
          )}
          {detail.bike && <p className="muted">{t("analysis.settingsHelp")}</p>}
          <div>
            <button
              onClick={() => {
                setEditing(true);
              }}
            >
              {t("analysis.editSettings")}
            </button>
          </div>
        </>
      )}
      {comparison && (
        <div className="stack" data-testid="comparison">
          <strong>
            {t("analysis.since")}{" "}
            <Link to={`/sessions/${comparison.previous.id}`}>{title(comparison.previous)}</Link>
          </strong>
          <ComparisonView comparison={comparison} />
        </div>
      )}
      {detail.bike && (
        <Link to={`/bikes/${detail.bike.id}`}>{t("analysis.bikeAnalyses")}</Link>
      )}
    </section>
  );
}

function Provenance({ p, profileName }: { p: ProvenanceOut; profileName: string }) {
  const { t } = useTranslation();
  return (
    <p className="muted caption" data-testid="provenance">
      {t("report.provenance", {
        model: p.model_id,
        sha: `${p.model_sha256.slice(0, SHORT_SHA)}…`,
        precision: p.precision.toUpperCase(),
        provider: p.provider,
        crop: t(`report.crop.${p.crop}`),
        algorithm: p.algorithm_version,
        profile: profileName,
        date: formatDate(p.analysed_at),
      })}{" "}
      {t("report.medical")}
    </p>
  );
}

function CaptureSection({ sessionId, capture }: { sessionId: string; capture: CaptureOut }) {
  const { t } = useTranslation();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const [calibrating, setCalibrating] = useState(false);
  const profiles = useQuery({ queryKey: ["profiles"], queryFn: engine.profiles });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["session", sessionId] });
  const profileId = capture.provenance?.profile_id;
  const profileName =
    (profiles.data ?? []).find((p) => p.id === profileId)?.name ?? profileId ?? "–";
  const knee = capture.analysis?.findings.find((f) => f.metric === "knee_bdc_flexion");
  const kneeBand: [number, number] | null = knee ? [knee.low, knee.high] : null;

  const deleteVideo = useMutation({
    mutationFn: () => engine.deleteVideo(capture.id),
    onSuccess: refresh,
  });
  const reanalyze = useMutation({
    mutationFn: (body: { profile_id?: string; mm_per_px?: number | null; side?: "left" | "right" }) =>
      engine.reanalyze(capture.id, body),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["angles", capture.id] });
      for (const key of ["sessions", "bike-analyses"]) {
        void queryClient.invalidateQueries({ queryKey: [key] });
      }
      await refresh();
    },
  });
  const side = capture.analysis?.side;
  const filmed = capture.filmed_side ?? null;

  return (
    <section className="stack" data-testid={`capture-${capture.id}`}>
      <h2 className="section-title">
        {t("session.viewTitle", { view: t(`analyze.${capture.view}`) })}
      </h2>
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
            value={profileId ?? ""}
            disabled={reanalyze.isPending}
            onChange={(e) => {
              if (e.target.value && e.target.value !== profileId) {
                reanalyze.mutate({ profile_id: e.target.value });
              }
            }}
          >
            {profileId === undefined && <option value="">…</option>}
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
        {side && (
          <label className="inline">
            {t("analyze.view")}
            <select
              value={side}
              disabled={reanalyze.isPending}
              onChange={(e) => {
                reanalyze.mutate({ side: e.target.value === "right" ? "right" : "left" });
              }}
            >
              <option value="left">{t("analyze.left")}</option>
              <option value="right">{t("analyze.right")}</option>
            </select>
          </label>
        )}
        {reanalyze.isPending && <span className="muted">{t("session.reanalyzing")}</span>}
      </div>
      {side && filmed && filmed !== side && (
        <div className="card row wrong-side" role="alert" data-testid="wrong-side">
          <span>
            <strong>{t(`session.wrongSide.${side}`)}</strong>{" "}
            {t(`session.wrongSide.filmed.${filmed}`)}
          </span>
          <button
            className="primary"
            disabled={reanalyze.isPending}
            onClick={() => {
              reanalyze.mutate({ side: filmed });
            }}
          >
            {t(`session.wrongSide.fix.${filmed}`)}
          </button>
        </div>
      )}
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
        <AnalysisPanel
          analysis={capture.analysis}
          mmPerPx={capture.camera.mm_per_px}
          profileName={profileName}
        />
      ) : (
        <p className="muted">{t("session.noAnalysis")}</p>
      )}
      <div className="report-visuals">
        {capture.analysis && capture.track_id && (
          <KneeChart captureId={capture.id} band={kneeBand} />
        )}
        <section className="card">
          <h2>{t("report.video")}</h2>
          {capture.has_video ? (
            <VideoOverlay capture={capture} />
          ) : (
            <p className="muted">{t("session.noVideo")}</p>
          )}
        </section>
      </div>
      {capture.provenance && <Provenance p={capture.provenance} profileName={profileName} />}
    </section>
  );
}

export function SessionPage() {
  const { t } = useTranslation();
  const { sessionId = "" } = useParams();
  const engine = useEngine();
  const navigate = useNavigate();

  const detail = useQuery({
    queryKey: ["session", sessionId],
    queryFn: () => engine.session(sessionId),
  });
  const deleteSession = useDeleteAnalysis(() => navigate("/analyses"));
  const exportSession = useMutation({
    mutationFn: () => engine.exportSession(sessionId),
    onSuccess: (doc) => {
      downloadJson(`openbikefit-analyse-${doc.detail.session.created_at.slice(0, 10)}.json`, doc);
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
            <header className="page-header">
              <p className="muted eyebrow" data-testid="report-context">
                {[
                  data.bike?.name,
                  [...views].map((v) => t(`analyze.${v}`)).join(" + "),
                  formatDate(data.session.created_at),
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
              <TitleHeader key={data.session.title ?? ""} detail={data} />
              <div className="row">
                {!(views.has("left") && views.has("right")) && (
                  <Link
                    className="button"
                    to={`/analyses/file?session=${sessionId}&view=${otherSide}`}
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
                    deleteSession.ask(sessionId);
                  }}
                >
                  {t("session.deleteSession")}
                </button>
              </div>
              {deleteSession.error && (
                <p className="error" role="alert">
                  {t("common.error", { message: deleteSession.error.message })}
                </p>
              )}
            </header>
            <BikeCard detail={data} />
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
            <section className="card row spread" data-testid="agent-link">
              <span>
                <strong>{t("report.agentTitle")}</strong>{" "}
                <span className="muted">{t("report.agentHelp")}</span>
              </span>
              <Link className="button" to="/agent">
                {t("report.agentLink")}
              </Link>
            </section>
          </div>
        );
      }}
    </QueryState>
  );
}
