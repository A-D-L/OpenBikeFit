// Fit profiles: one at a time with its posture, or all compared on a measure (issue #72).
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useEngine } from "../../shared/api/context";
import type { ProfileOut } from "../../shared/api/types";
import { QueryState } from "../../shared/ui/QueryState";
import { PostureSketch } from "./PostureSketch";
import { commonScale, rangedMetrics, type RangeOut } from "./scale";

function Band({ range, scale: [min, max] }: { range: RangeOut; scale: [number, number] }) {
  const percent = (v: number) => ((v - min) / (max - min)) * 100;
  return (
    <span className="band" aria-hidden="true">
      <span
        style={{
          left: `${String(percent(range.low))}%`,
          right: `${String(100 - percent(range.high))}%`,
        }}
      />
    </span>
  );
}

function RangeText({ range }: { range: RangeOut }) {
  return (
    <span className="band-range metric-sm">
      {range.low}–{range.high}°
    </span>
  );
}

function About({ profile }: { profile: ProfileOut }) {
  const { t } = useTranslation();
  const approach = profile.approach;
  return (
    <div className="stack profile-about">
      {approach && (
        <div className="row">
          <span className="badge neutral">
            {t("profiles.evidence")} : {t(`profiles.evidenceLevel.${approach.evidence}`)}
          </span>
          {approach.basis === "static_converted" && (
            <span className="badge warn">
              {t("profiles.converted", { offset: approach.static_offset_deg })}
            </span>
          )}
          {approach.needs.map((need) => (
            <span key={need} className="badge warn">
              {t(`profiles.needs.${need}`, need)}
            </span>
          ))}
        </div>
      )}
      <h2>{profile.name}</h2>
      <p>{profile.description}</p>
      {approach && (
        <>
          <p className="muted">{approach.philosophy}</p>
          <div>
            <span className="muted caption">{t("profiles.order")}</span>
            <ol className="order">
              {approach.order.map((area) => (
                <li key={area}>{t(`profiles.area.${area}`)}</li>
              ))}
            </ol>
          </div>
        </>
      )}
    </div>
  );
}

function OneProfile({
  profiles,
  profile,
  onPick,
}: {
  profiles: ProfileOut[];
  profile: ProfileOut;
  onPick: (id: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <>
      <div className="pills" role="group" aria-label={t("profiles.choose")}>
        {profiles.map((p) => (
          <button
            key={p.id}
            aria-pressed={p.id === profile.id}
            onClick={() => {
              onPick(p.id);
            }}
          >
            {p.name}
          </button>
        ))}
      </div>
      <section className="card profile-hero" data-testid="profile">
        <PostureSketch profile={profile} />
        <About profile={profile} />
      </section>
      <div className="stack profile-ranges">
        {Object.entries(profile.ranges).map(([metric, range]) => (
          <details key={metric} className="card band-row" data-testid={`range-${metric}`}>
            <summary>
              <strong>{t(`metric.${metric}`, metric)}</strong>
              <Band range={range} scale={commonScale(profiles, metric)} />
              <RangeText range={range} />
            </summary>
            {range.note && <p>{range.note}</p>}
            {range.sources.length > 0 && (
              <>
                <span className="muted caption">{t("profiles.sources")}</span>
                <ul className="muted">
                  {range.sources.map((source) => (
                    <li key={source}>{source}</li>
                  ))}
                </ul>
              </>
            )}
          </details>
        ))}
      </div>
    </>
  );
}

function Compare({ profiles, onOpen }: { profiles: ProfileOut[]; onOpen: (id: string) => void }) {
  const { t } = useTranslation();
  const metrics = rangedMetrics(profiles);
  const [picked, setPicked] = useState<string | null>(null);
  const metric = picked ?? metrics[0];
  if (metric === undefined) return null;
  const scale = commonScale(profiles, metric);
  return (
    <>
      <div className="pills" role="group" aria-label={t("profiles.compared")}>
        {metrics.map((m) => (
          <button
            key={m}
            aria-pressed={m === metric}
            onClick={() => {
              setPicked(m);
            }}
          >
            {t(`metric.${m}`, m)}
          </button>
        ))}
      </div>
      <section className="card" data-testid="compare">
        <ul className="plain">
          {profiles.map((p) => {
            const range = p.ranges[metric];
            return (
              <li key={p.id} className="band-row">
                <button
                  className="link"
                  onClick={() => {
                    onOpen(p.id);
                  }}
                >
                  {p.name}
                </button>
                {range ? (
                  <>
                    <Band range={range} scale={scale} />
                    <RangeText range={range} />
                  </>
                ) : (
                  <span className="muted">{t("profiles.noRange")}</span>
                )}
              </li>
            );
          })}
        </ul>
        <p className="muted caption">{t("profiles.scale", { min: scale[0], max: scale[1] })}</p>
      </section>
    </>
  );
}

function Profiles({ profiles }: { profiles: ProfileOut[] }) {
  const { t } = useTranslation();
  const [view, setView] = useState<"one" | "compare">("one");
  const [id, setId] = useState<string | null>(null);
  const profile = profiles.find((p) => p.id === id) ?? profiles[0];
  if (!profile) return null;
  return (
    <div className="stack">
      <div className="header-row">
        <header className="page-header">
          <h1>{t("profiles.title")}</h1>
          <p className="muted">{t("profiles.intro")}</p>
        </header>
        <div className="segmented" role="group" aria-label={t("profiles.view")}>
          {(["one", "compare"] as const).map((v) => (
            <button
              key={v}
              aria-pressed={v === view}
              onClick={() => {
                setView(v);
              }}
            >
              {t(`profiles.views.${v}`)}
            </button>
          ))}
        </div>
      </div>
      {view === "one" ? (
        <OneProfile profiles={profiles} profile={profile} onPick={setId} />
      ) : (
        <Compare
          profiles={profiles}
          onOpen={(picked) => {
            setId(picked);
            setView("one");
          }}
        />
      )}
    </div>
  );
}

export function ProfilesPage() {
  const engine = useEngine();
  const profiles = useQuery({ queryKey: ["profiles"], queryFn: engine.profiles });
  return <QueryState query={profiles}>{(list) => <Profiles profiles={list} />}</QueryState>;
}
