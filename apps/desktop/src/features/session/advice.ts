// Pure helpers that turn an analysis into what the rider reads (kept out of components: testable).
import type { FindingOut, QualityOut, RecommendationOut } from "../../shared/api/types";
import type { Tone } from "../../shared/ui/Badge";

/** Status colour of a finding: in range, near the edge, or clearly out (CHARTE.md: never colour alone). */
export const NEAR_EDGE_DEG = 3;

export function findingTone(f: FindingOut): Tone {
  if (f.verdict === "in_range") return "ok";
  if (f.verdict === "unknown") return "warn";
  const distance = Math.abs(f.distance_to_edge ?? Number.POSITIVE_INFINITY);
  return distance <= NEAR_EDGE_DEG ? "warn" : "bad";
}

export function qualityTone(q: QualityOut): Tone {
  if (q.level === "high") return "ok";
  return q.level === "medium" ? "warn" : "bad";
}

export interface AdviceText {
  key: string;
  values: Record<string, number>;
}

/** i18n key and values of a recommendation's headline. */
export function adviceHeadline(r: RecommendationOut): AdviceText {
  if (r.direction === 0) return { key: "advice.keep", values: {} };
  const raise = r.direction > 0;
  if (r.change_mm == null) {
    return { key: raise ? "advice.raiseNoScale" : "advice.lowerNoScale", values: {} };
  }
  return { key: raise ? "advice.raise" : "advice.lower", values: { mm: Math.abs(r.change_mm) } };
}
