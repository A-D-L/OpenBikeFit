// Complete review: what the rider feels (questionnaire) combined with what the video measured,
// read through a fitting approach (school of thought). docs/BIKEFITTING.md §5.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useEngine } from "../../shared/api/context";
import type {
  AdviceOut,
  ProfileOut,
  SymptomIO,
  SymptomReportIO,
} from "../../shared/api/types";
import {
  CHANGES,
  RED_FLAGS,
  SIDES,
  TRIGGERS,
  ZONES,
  hypothesesFor,
  newSymptom,
  stepText,
  supportTone,
  toggle,
} from "./fit";

const DEFAULT_PROFILE = "road-endurance";
const MAX_INTENSITY = 10;

function SymptomRow({
  index,
  symptom,
  onChange,
  onRemove,
}: {
  index: number;
  symptom: SymptomIO;
  onChange: (s: SymptomIO) => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation();
  const intensity = symptom.intensity ?? 0;
  return (
    <fieldset className="card stack symptom" data-testid={`symptom-${String(index)}`}>
      <legend>{t("fit.symptomN", { n: index + 1 })}</legend>
      <div className="row">
        <label className="inline">
          {t("fit.zoneLabel")}
          <select
            value={symptom.zone}
            onChange={(e) => {
              onChange({ ...symptom, zone: e.target.value as SymptomIO["zone"] });
            }}
          >
            {ZONES.map((z) => (
              <option key={z} value={z}>
                {t(`fit.zone.${z}`)}
              </option>
            ))}
          </select>
        </label>
        <label className="inline">
          {t("fit.sideLabel")}
          <select
            value={symptom.side ?? "both"}
            onChange={(e) => {
              onChange({ ...symptom, side: e.target.value as SymptomIO["side"] });
            }}
          >
            {SIDES.map((s) => (
              <option key={s} value={s}>
                {t(`fit.side.${s}`)}
              </option>
            ))}
          </select>
        </label>
        <label className="inline">
          {t("fit.intensity", { value: intensity })}
          <input
            type="range"
            min={0}
            max={MAX_INTENSITY}
            value={intensity}
            onChange={(e) => {
              onChange({ ...symptom, intensity: Number(e.target.value) });
            }}
          />
        </label>
        <label className="inline">
          {t("fit.weeks")}
          <input
            type="number"
            min={0}
            step={1}
            className="narrow"
            value={symptom.weeks ?? ""}
            onChange={(e) => {
              onChange({
                ...symptom,
                weeks: e.target.value === "" ? null : Number(e.target.value),
              });
            }}
          />
        </label>
        <button className="link" onClick={onRemove}>
          {t("fit.remove")}
        </button>
      </div>
      <div className="row wrap">
        <span className="muted">{t("fit.whenWorse")}</span>
        {TRIGGERS.map((tr) => (
          <label key={tr} className="inline check">
            <input
              type="checkbox"
              checked={(symptom.triggers ?? []).includes(tr)}
              onChange={(e) => {
                onChange({ ...symptom, triggers: toggle(symptom.triggers, tr, e.target.checked) });
              }}
            />
            {t(`fit.trigger.${tr}`)}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function SymptomForm({
  initial,
  saving,
  onSave,
}: {
  initial: SymptomReportIO;
  saving: boolean;
  onSave: (r: SymptomReportIO) => void;
}) {
  const { t } = useTranslation();
  const [report, setReport] = useState<SymptomReportIO>(initial);
  const symptoms = report.symptoms ?? [];
  const setSymptoms = (list: SymptomIO[]) => {
    setReport({ ...report, symptoms: list });
  };
  return (
    <form
      className="stack"
      data-testid="symptom-form"
      onSubmit={(e) => {
        e.preventDefault();
        onSave(report);
      }}
    >
      <fieldset className="card stack" data-testid="red-flags">
        <legend>{t("fit.redFlagsTitle")}</legend>
        <p className="muted">{t("fit.redFlagsHelp")}</p>
        <div className="checks">
          {RED_FLAGS.map((f) => (
            <label key={f} className="inline check">
              <input
                type="checkbox"
                checked={(report.red_flags ?? []).includes(f)}
                onChange={(e) => {
                  setReport({ ...report, red_flags: toggle(report.red_flags, f, e.target.checked) });
                }}
              />
              {t(`fit.redFlag.${f}`)}
            </label>
          ))}
        </div>
      </fieldset>

      {symptoms.map((s, i) => (
        <SymptomRow
          key={i}
          index={i}
          symptom={s}
          onChange={(next) => {
            setSymptoms(symptoms.map((x, j) => (j === i ? next : x)));
          }}
          onRemove={() => {
            setSymptoms(symptoms.filter((_, j) => j !== i));
          }}
        />
      ))}
      <div className="row">
        <button
          type="button"
          onClick={() => {
            setSymptoms([...symptoms, newSymptom()]);
          }}
        >
          {t("fit.addSymptom")}
        </button>
      </div>

      <fieldset className="card stack">
        <legend>{t("fit.changesTitle")}</legend>
        <div className="checks">
          {CHANGES.map((c) => (
            <label key={c} className="inline check">
              <input
                type="checkbox"
                checked={(report.recent_changes ?? []).includes(c)}
                onChange={(e) => {
                  setReport({
                    ...report,
                    recent_changes: toggle(report.recent_changes, c, e.target.checked),
                  });
                }}
              />
              {t(`fit.change.${c}`)}
            </label>
          ))}
        </div>
        <label className="inline check">
          <input
            type="checkbox"
            checked={report.no_improvement_after_changes ?? false}
            onChange={(e) => {
              setReport({ ...report, no_improvement_after_changes: e.target.checked });
            }}
          />
          {t("fit.noImprovement")}
        </label>
      </fieldset>
      <div className="row">
        <button type="submit" className="primary" disabled={saving}>
          {t("fit.save")}
        </button>
      </div>
    </form>
  );
}

function ApproachCard({ profile }: { profile: ProfileOut }) {
  const { t } = useTranslation();
  const a = profile.approach;
  if (!a) return <p className="muted">{profile.description}</p>;
  return (
    <div className="stack" data-testid="approach">
      <p>
        <span className={`badge ${a.evidence === "S" ? "ok" : "warn"}`}>
          {t(`fit.evidence.${a.evidence}`)}
        </span>{" "}
        {a.philosophy}
      </p>
      {a.basis === "static_converted" && (
        <p className="muted">{t("fit.staticConverted", { offset: a.static_offset_deg })}</p>
      )}
      <p className="muted">
        {t("fit.order", { order: a.order.map((o) => t(`fit.area.${o}`)).join(" → ") })}
      </p>
      {a.needs.length > 0 && (
        <p className="muted">
          {t("fit.needs", { views: a.needs.map((v) => t(`fit.view.${v}`)).join(", ") })}
        </p>
      )}
    </div>
  );
}

export function AdviceView({ advice }: { advice: AdviceOut }) {
  const { t } = useTranslation();
  const symptoms = advice.report.symptoms ?? [];
  if (advice.referral) {
    return (
      <div className="card referral" role="alert" data-testid="referral">
        <h3>{t("fit.referralTitle")}</h3>
        <p>{t("fit.referral")}</p>
      </div>
    );
  }
  if (symptoms.length === 0) {
    return <p className="muted">{t("fit.noSymptoms")}</p>;
  }
  return (
    <div className="stack" data-testid="fit-advice">
      {advice.consult && (
        <p className="badge warn" role="note">
          {t("fit.consult")}
        </p>
      )}
      {!advice.measured && <p className="muted">{t("fit.notMeasured")}</p>}
      <section className="stack">
        <h3>{t("fit.planTitle")}</h3>
        {advice.plan.length === 0 ? (
          <p className="muted">{t("fit.noPlan")}</p>
        ) : (
          <ol className="plan" data-testid="plan">
            {advice.plan.map((step) => {
              const text = stepText(step);
              return (
                <li key={step.adjust} className={step.now ? "now" : undefined}>
                  {step.now && <span className="badge ok">{t("fit.now")}</span>}{" "}
                  <strong>{t(text.key, text.values)}</strong>{" "}
                  <span className={`badge ${step.measured ? "ok" : "warn"}`}>
                    {t(step.measured ? "fit.measured" : "fit.fromSymptom")}
                  </span>
                  {step.likely && <span className="muted"> · {t("fit.likely")}</span>}
                  <span className="muted">
                    {" "}
                    · {step.because.map((c) => t(`fit.cause.${c}`)).join(", ")}
                  </span>
                </li>
              );
            })}
          </ol>
        )}
        <p className="muted">{t("fit.oneAtATime")}</p>
      </section>
      <section className="stack">
        <h3>{t("fit.whyTitle")}</h3>
        {symptoms.map((s, i) => (
          <div key={i} className="stack" data-testid={`hypotheses-${String(i)}`}>
            <h4>
              {t(`fit.zone.${s.zone}`)}
              {s.side && s.side !== "both" ? ` · ${t(`fit.side.${s.side}`)}` : ""}
            </h4>
            <ul className="hypotheses">
              {hypothesesFor(advice.hypotheses, i).map((h) => (
                <li key={h.cause}>
                  <span className={`badge ${supportTone(h)}`}>{t(`fit.support.${h.support}`)}</span>{" "}
                  {t(`fit.cause.${h.cause}`)}{" "}
                  <span className="muted">
                    ({t(`fit.evidence.${h.evidence}`)}
                    {h.needs_view ? ` · ${t("fit.needsView", { view: t(`fit.view.${h.needs_view}`) })}` : ""}
                    {h.likely ? ` · ${t("fit.likely")}` : ""})
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </section>
      {advice.missing_views.length > 0 && (
        <p className="muted">
          {t("fit.missingViews", {
            views: advice.missing_views.map((v) => t(`fit.view.${v}`)).join(", "),
          })}
        </p>
      )}
    </div>
  );
}

export function FitReview({ sessionId }: { sessionId: string }) {
  const { t } = useTranslation();
  const engine = useEngine();
  const queryClient = useQueryClient();
  const [profileId, setProfileId] = useState(DEFAULT_PROFILE);
  const [editing, setEditing] = useState(false);
  const profiles = useQuery({ queryKey: ["profiles"], queryFn: engine.profiles });
  const report = useQuery({
    queryKey: ["symptoms", sessionId],
    queryFn: () => engine.symptoms(sessionId),
  });
  const advice = useQuery({
    queryKey: ["advice", sessionId, profileId],
    queryFn: () => engine.advice(sessionId, profileId),
  });
  const save = useMutation({
    mutationFn: (r: SymptomReportIO) => engine.saveSymptoms(sessionId, r),
    onSuccess: async () => {
      setEditing(false);
      await queryClient.invalidateQueries({ queryKey: ["symptoms", sessionId] });
      await queryClient.invalidateQueries({ queryKey: ["advice", sessionId] });
    },
  });
  // No questionnaire yet: show the form straight away.
  const showForm = editing || (report.isSuccess && (report.data.symptoms ?? []).length === 0);
  const profile = (profiles.data ?? []).find((p) => p.id === profileId);

  return (
    <section className="card stack" data-testid="fit-review">
      <h2>{t("fit.title")}</h2>
      <p className="muted">{t("fit.intro")}</p>
      <label className="inline">
        {t("fit.approach")}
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
      {profile && <ApproachCard profile={profile} />}

      {showForm && report.data ? (
        <SymptomForm
          initial={report.data}
          saving={save.isPending}
          onSave={(r) => {
            save.mutate(r);
          }}
        />
      ) : (
        <div className="row">
          <button
            onClick={() => {
              setEditing(true);
            }}
          >
            {t("fit.editSymptoms")}
          </button>
        </div>
      )}
      {save.error && (
        <p className="error" role="alert">
          {t("common.error", { message: save.error.message })}
        </p>
      )}
      {advice.data && !showForm && <AdviceView advice={advice.data} />}
      {advice.error && (
        <p className="error" role="alert">
          {t("common.error", { message: advice.error.message })}
        </p>
      )}
      <p className="muted caption" data-testid="fit-safety">
        {t("fit.safety")}
      </p>
    </section>
  );
}
