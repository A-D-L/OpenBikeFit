import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useEngine } from "../../shared/api/context";
import { formatBytes } from "../../shared/format";
import { QueryState } from "../../shared/ui/QueryState";
import { ModelDownload, useModels } from "../models/ModelDownload";
import { AgentConnection } from "./AgentConnection";

export function SettingsPage() {
  const { t } = useTranslation();
  const engine = useEngine();
  const models = useModels();
  const profiles = useQuery({ queryKey: ["profiles"], queryFn: engine.profiles });
  const storage = useQuery({ queryKey: ["storage"], queryFn: engine.storage });
  const version = useQuery({ queryKey: ["version"], queryFn: engine.version });

  return (
    <div className="stack">
      <h1>{t("settings.title")}</h1>

      <section className="card">
        <h2>{t("settings.models")}</h2>
        <QueryState query={models}>
          {(list) => (
            <ul className="plain">
              {list
                .filter((m) => m.supported)
                .map((m) => (
                  <li key={m.id}>
                    <div className="row" style={{ justifyContent: "space-between" }}>
                      <strong>{m.id}</strong>
                      <span className="muted">
                        {m.default && <>{t("settings.default")} · </>}
                        {m.installed ? t("settings.installed") : t("settings.notInstalled")}
                      </span>
                    </div>
                    {!m.installed && <ModelDownload model={m} />}
                    <span className="muted">
                      {t("settings.license", { license: m.weights_license })}
                    </span>
                    {m.training_data_caveat && <p className="muted">{m.training_data_caveat}</p>}
                  </li>
                ))}
            </ul>
          )}
        </QueryState>
      </section>

      <section className="card">
        <h2>{t("settings.profiles")}</h2>
        <QueryState query={profiles}>
          {(list) => (
            <ul className="plain">
              {list.map((p) => (
                <li key={p.id}>
                  <strong>{p.name}</strong>
                  <p className="muted">{p.description}</p>
                  <ul>
                    {Object.entries(p.ranges).map(([metric, r]) => (
                      <li key={metric}>
                        {t(`metric.${metric}`)} : {r.low}–{r.high}°{" "}
                        {r.sources.length > 0 && (
                          <span className="muted">
                            ({t("settings.sources")} : {r.sources.join(" ; ")})
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
          )}
        </QueryState>
      </section>

      <AgentConnection />

      <section className="card">
        <QueryState query={storage}>
          {(s) => <p>{t("settings.storage", { size: formatBytes(s.videos_bytes) })}</p>}
        </QueryState>
        <QueryState query={version}>
          {(v) => (
            <p className="muted">
              {t("settings.version", {
                engine: v.engine,
                protocol: v.protocol,
                algorithm: v.algorithm,
              })}
            </p>
          )}
        </QueryState>
      </section>
    </div>
  );
}
