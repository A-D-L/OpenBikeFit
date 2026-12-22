// Pure helpers for the symptom questionnaire and the complete advice (docs/BIKEFITTING.md).
import type {
  HypothesisOut,
  PlanStepOut,
  SymptomIO,
  SymptomReportIO,
} from "../../shared/api/types";
import type { Tone } from "../../shared/ui/Badge";

export const ZONES: SymptomIO["zone"][] = [
  "knee_front",
  "knee_back",
  "knee_inner",
  "knee_outer",
  "achilles_calf",
  "forefoot",
  "hip_front",
  "hip_side",
  "low_back",
  "neck_shoulders",
  "hands",
  "saddle",
  "reaching",
  "sliding",
];

export const SIDES: NonNullable<SymptomIO["side"]>[] = ["left", "right", "both", "central"];

export const TRIGGERS: NonNullable<SymptomIO["triggers"]>[number][] = [
  "climbing",
  "big_gear",
  "sprinting",
  "drops",
  "long_rides",
  "high_cadence",
];

export const RED_FLAGS: NonNullable<SymptomReportIO["red_flags"]>[number][] = [
  "trauma",
  "swelling_or_locking",
  "rest_or_night_pain",
  "infection_signs",
  "persistent_numbness",
  "weakness",
  "genital_or_bladder",
  "back_with_leg_symptoms",
  "calf_swelling",
  "chest_or_faintness",
  "cold_or_discoloured",
  "lump_behind_knee",
  "young_rider_joint_pain",
];

export const CHANGES: NonNullable<SymptomReportIO["recent_changes"]>[number][] = [
  "bike",
  "saddle",
  "shoes",
  "cleats",
  "insoles",
  "cranks",
  "position",
  "volume",
];

export const DEFAULT_INTENSITY = 3;

export function newSymptom(zone: SymptomIO["zone"] = "knee_front"): SymptomIO {
  return { zone, side: "both", kind: "pain", intensity: DEFAULT_INTENSITY, triggers: [] };
}

/** Add or remove a value of a list (checkbox groups). */
export function toggle<T>(list: readonly T[] | undefined, value: T, on: boolean): T[] {
  const rest = (list ?? []).filter((v) => v !== value);
  return on ? [...rest, value] : rest;
}

export function supportTone(h: HypothesisOut): Tone {
  if (h.support === "supported") return "bad"; // the measurement shows the problem
  if (h.support === "untested") return "warn";
  return "ok"; // measured and normal, or the opposite
}

export interface StepText {
  key: string;
  values: Record<string, string | number>;
}

/** i18n key and values of a plan step: "Monter la selle de 5 mm". */
export function stepText(step: PlanStepOut): StepText {
  const amount = step.step > 0 && step.unit ? formatAmount(step.step, step.unit) : "";
  return { key: `fit.adjust.${step.adjust}`, values: { amount } };
}

function formatAmount(value: number, unit: string): string {
  return unit === "deg" ? `${formatStep(value)}°` : `${formatStep(value)} ${unit}`;
}

function formatStep(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

/** Hypotheses of one symptom, the measured ones first. */
export function hypothesesFor(all: HypothesisOut[], symptom: number): HypothesisOut[] {
  const rank: Record<HypothesisOut["support"], number> = {
    supported: 0,
    untested: 1,
    not_supported: 2,
    contradicted: 3,
  };
  return all.filter((h) => h.symptom === symptom).sort((a, b) => rank[a.support] - rank[b.support]);
}
