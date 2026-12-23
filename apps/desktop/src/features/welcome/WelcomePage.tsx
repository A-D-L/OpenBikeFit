import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useEngine } from "../../shared/api/context";
import { formatProviders } from "../../shared/format";
import { ModelDownload, useModels } from "../models/ModelDownload";
import { markWelcomed } from "./welcome";

const STEPS = ["bike", "camera", "pedal"] as const;

/** First launch (maquette FirstRun): what the app does, the hardware, and three steps. */
export function WelcomePage() {
  const { t } = useTranslation();
  const engine = useEngine();
  const version = useQuery({ queryKey: ["version"], queryFn: engine.version });
  const models = useModels();
  const model = models.data?.find((m) => m.default);

  return (
    <div className="stack welcome">
      <header className="page-header">
        <h1>{t("welcome.title")}</h1>
        <p className="muted">{t("welcome.intro")}</p>
      </header>

      <section className="card stack" data-testid="hardware">
        <h2>{t("welcome.hardware")}</h2>
        <p className="tone-ok">
          ✓{" "}
          {t("welcome.engine", {
            providers: version.data ? formatProviders(version.data.providers) : "…",
          })}
        </p>
        {models.isSuccess && !model && <p className="muted">{t("welcome.noModel")}</p>}
        {model && (
          <>
            {!model.installed && <p>{t("welcome.modelNeeded")}</p>}
            <ModelDownload model={model} />
          </>
        )}
      </section>

      <section className="card stack">
        <h2>{t("welcome.stepsTitle")}</h2>
        <ol className="advice-list">
          {STEPS.map((step) => (
            <li key={step}>
              <span className="advice-mark todo" aria-hidden="true" />
              <div>
                <strong>{t(`welcome.steps.${step}.title`)}</strong>
                <p className="muted">{t(`welcome.steps.${step}.detail`)}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <div className="row">
        <Link className="button primary" to="/bikes" onClick={markWelcomed}>
          {t("welcome.addBike")}
        </Link>
        <Link className="button" to="/analyses/file" onClick={markWelcomed}>
          {t("welcome.import")}
        </Link>
        <Link to="/" onClick={markWelcomed}>
          {t("welcome.skip")}
        </Link>
      </div>
      <p className="muted caption">{t("welcome.medical")}</p>
    </div>
  );
}
