import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { useNavigate, useParams } from "react-router";

import { useEngine } from "../../shared/api/context";
import { formatDate } from "../../shared/format";
import { QueryState } from "../../shared/ui/QueryState";
import { AnalysisPanel } from "./AnalysisPanel";
import { VideoOverlay } from "./VideoOverlay";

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
  const deleteVideo = useMutation({
    mutationFn: (captureId: string) => engine.deleteVideo(captureId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["session", sessionId] }),
  });
  const deleteSession = useMutation({
    mutationFn: () => engine.deleteSession(sessionId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["sessions"] });
      await navigate("/");
    },
  });

  return (
    <QueryState query={detail}>
      {(data) => (
        <div className="stack">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <h1>{t("session.title", { date: formatDate(data.session.created_at) })}</h1>
            <button
              className="danger"
              onClick={() => {
                if (window.confirm(t("session.confirmDelete"))) deleteSession.mutate();
              }}
            >
              {t("session.deleteSession")}
            </button>
          </div>
          {data.captures.map((capture) => (
            <section key={capture.id} className="stack">
              {capture.has_video ? (
                <>
                  <VideoOverlay capture={capture} />
                  <div>
                    <button
                      onClick={() => {
                        deleteVideo.mutate(capture.id);
                      }}
                    >
                      {t("session.deleteVideo")}
                    </button>
                  </div>
                </>
              ) : (
                <p className="muted">{t("session.noVideo")}</p>
              )}
              {capture.analysis ? (
                <AnalysisPanel analysis={capture.analysis} />
              ) : (
                <p className="muted">{t("session.noAnalysis")}</p>
              )}
            </section>
          ))}
        </div>
      )}
    </QueryState>
  );
}
