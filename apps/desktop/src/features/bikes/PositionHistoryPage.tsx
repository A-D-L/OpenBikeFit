import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";

import { useEngine } from "../../shared/api/context";
import type { HistoryEntryOut, SettingOut } from "../../shared/api/types";
import { formatDate, formatNumber } from "../../shared/format";
import { QueryState } from "../../shared/ui/QueryState";
import { Badge } from "../session/AnalysisPanel";
import { DifferenceList } from "../session/DifferenceList";
import { qualityTone } from "../session/advice";
import { parseSettings, settingsToForm, signed } from "./settings";

function RevisionForm({
  positionId,
  keys,
  initial,
  onSaved,
}: {
  positionId: string;
  keys: SettingOut[];
  initial: Record<string, number> | undefined;
  onSaved: () => void;
}) {
  const { t } = useTranslation();
  const engine = useEngine();
  const [form, setForm] = useState<Record<string, string>>(() => settingsToForm(initial));
  const [note, setNote] = useState("");
  const { settings, invalid } = parseSettings(form);
  const save = useMutation({
    mutationFn: () => engine.addRevision(positionId, { settings, note }),
    onSuccess: onSaved,
  });
  return (
    <form
      className="card stack"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <h2>{t("history.newRevision")}</h2>
      <div className="grid">
        {keys.map((k) => (
          <label key={k.key}>
            {t(`settingKeys.${k.key}`)} ({t(`units.${k.unit}`)})
            <input
              inputMode="decimal"
              value={form[k.key] ?? ""}
              aria-invalid={invalid.includes(k.key)}
              onChange={(e) => {
                setForm((f) => ({ ...f, [k.key]: e.target.value }));
              }}
            />
          </label>
        ))}
      </div>
      <label>
        {t("history.note")}
        <input
          value={note}
          onChange={(e) => {
            setNote(e.target.value);
          }}
        />
      </label>
      {save.error && (
        <p className="error" role="alert">
          {t("common.error", { message: save.error.message })}
        </p>
      )}
      <div>
        <button className="primary" type="submit" disabled={invalid.length > 0}>
          {t("history.save")}
        </button>
      </div>
    </form>
  );
}

function Entry({ entry, units }: { entry: HistoryEntryOut; units: Record<string, string> }) {
  const { t } = useTranslation();
  const changed = Object.entries(entry.adjustment);
  const settings = Object.entries(entry.revision.settings);
  return (
    <section className="card stack" data-testid="history-entry">
      <h2>{t("history.revision", { date: formatDate(entry.revision.created_at) })}</h2>
      {entry.revision.note && <p>{entry.revision.note}</p>}
      {settings.length > 0 && (
        <p className="muted">
          {settings
            .map(([k, v]) => `${t(`settingKeys.${k}`)} ${formatNumber(v, 1)} ${t(`units.${units[k] ?? "mm"}`)}`)
            .join(" · ")}
        </p>
      )}
      <div>
        <strong>{t("history.changed")} : </strong>
        {changed.length === 0 ? (
          <span className="muted">{t("history.unchanged")}</span>
        ) : (
          changed.map(([k, v]) => (
            <span key={k} className="badge warn" style={{ marginRight: 8 }}>
              {t(`settingKeys.${k}`)} {signed(v, 1)} {t(`units.${units[k] ?? "mm"}`)}
            </span>
          ))
        )}
      </div>
      <div>
        <strong>{t("history.sessions")}</strong>
        {entry.sessions.length === 0 ? (
          <p className="muted">{t("history.noSession")}</p>
        ) : (
          <ul className="plain">
            {entry.sessions.map(({ session, analysis }) => (
              <li key={session.id} className="row" style={{ justifyContent: "space-between" }}>
                <span>
                  {formatDate(session.created_at)}
                  {analysis && (
                    <>
                      {" · "}
                      {t("metric.knee_bdc_flexion")}{" "}
                      {formatNumber(analysis.metrics.knee_bdc_flexion?.median)}°{" "}
                      <Badge
                        tone={qualityTone(analysis.quality)}
                        label={t(`quality.${analysis.quality.level}`)}
                      />
                    </>
                  )}
                </span>
                <Link to={`/sessions/${session.id}`}>{t("sessions.open")}</Link>
              </li>
            ))}
          </ul>
        )}
      </div>
      {entry.changes.length > 0 && (
        <div>
          <strong>{t("history.effects")}</strong>
          <p className="muted">{t("history.effectsHelp")}</p>
          <DifferenceList differences={entry.changes} kind="change" />
        </div>
      )}
    </section>
  );
}

export function PositionHistoryPage() {
  const { t } = useTranslation();
  const { positionId = "" } = useParams();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const history = useQuery({
    queryKey: ["history", positionId],
    queryFn: () => engine.positionHistory(positionId),
  });
  const keys = useQuery({ queryKey: ["bike-settings"], queryFn: engine.bikeSettings });
  const [editing, setEditing] = useState(false);

  return (
    <QueryState query={history}>
      {(h) => {
        const latest = h.entries.at(-1);
        const units = Object.fromEntries((keys.data ?? []).map((k) => [k.key, k.unit]));
        return (
          <div className="stack">
            <h1>{t("history.title", { bike: h.bike.name, position: h.position.name })}</h1>
            <div className="row">
              <button
                className={editing ? "" : "primary"}
                onClick={() => {
                  setEditing((v) => !v);
                }}
              >
                {editing ? t("common.cancel") : t("history.newRevision")}
              </button>
              <Link className="button" to={`/analyze?position=${h.position.id}`}>
                {t("history.measure")}
              </Link>
            </div>
            {editing && keys.data && (
              <RevisionForm
                positionId={h.position.id}
                keys={keys.data}
                initial={latest?.revision.settings}
                onSaved={() => {
                  setEditing(false);
                  void queryClient.invalidateQueries({ queryKey: ["history", positionId] });
                }}
              />
            )}
            {h.entries.length === 0 ? (
              <p className="muted">{t("history.empty")}</p>
            ) : (
              [...h.entries]
                .reverse()
                .map((entry) => <Entry key={entry.revision.id} entry={entry} units={units} />)
            )}
          </div>
        );
      }}
    </QueryState>
  );
}
