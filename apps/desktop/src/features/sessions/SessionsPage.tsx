import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useEngine } from "../../shared/api/context";
import { formatDate } from "../../shared/format";
import { QueryState } from "../../shared/ui/QueryState";

export function SessionsPage() {
  const { t } = useTranslation();
  const engine = useEngine();
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: engine.sessions });

  return (
    <div className="stack">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h1>{t("sessions.title")}</h1>
        <Link className="button primary" to="/analyze">
          {t("sessions.new")}
        </Link>
      </div>
      <QueryState query={sessions}>
        {(list) =>
          list.length === 0 ? (
            <p className="muted">{t("sessions.empty")}</p>
          ) : (
            <ul className="plain card">
              {list.map((s) => (
                <li key={s.id} className="row" style={{ justifyContent: "space-between" }}>
                  <span>
                    {formatDate(s.created_at)}
                    {s.note && <span className="muted"> · {s.note}</span>}
                  </span>
                  <Link to={`/sessions/${s.id}`}>{t("sessions.open")}</Link>
                </li>
              ))}
            </ul>
          )
        }
      </QueryState>
    </div>
  );
}
