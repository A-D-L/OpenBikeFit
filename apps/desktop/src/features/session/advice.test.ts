import type { FindingOut, RecommendationOut } from "../../shared/api/types";
import { adviceHeadline, barBounds, findingTone } from "./advice";

const finding = (over: Partial<FindingOut>): FindingOut => ({
  metric: "knee_bdc_flexion",
  value: 38,
  low: 33,
  high: 43,
  verdict: "in_range",
  distance_to_edge: 0,
  ...over,
});

const advice = (over: Partial<RecommendationOut>): RecommendationOut => ({
  kind: "saddle_height",
  change_mm: 6,
  direction: 1,
  current_value: 48,
  target_value: 41,
  rationale: "knee_too_bent",
  ...over,
});

describe("advice", () => {
  it("never relies on colour alone: every tone maps from an explicit verdict", () => {
    expect(findingTone(finding({}))).toBe("ok");
    expect(findingTone(finding({ verdict: "above", distance_to_edge: 2 }))).toBe("warn");
    expect(findingTone(finding({ verdict: "below", distance_to_edge: -8 }))).toBe("bad");
    expect(findingTone(finding({ verdict: "unknown", value: null }))).toBe("warn");
  });

  it("says millimetres only when there is a scale", () => {
    expect(adviceHeadline(advice({}))).toEqual({ key: "advice.raise", values: { mm: 6 } });
    expect(adviceHeadline(advice({ direction: -1, change_mm: -4 }))).toEqual({
      key: "advice.lower",
      values: { mm: 4 },
    });
    expect(adviceHeadline(advice({ change_mm: null })).key).toBe("advice.raiseNoScale");
    expect(adviceHeadline(advice({ direction: 0, change_mm: 0 })).key).toBe("advice.keep");
  });

  it("keeps the value and the range on the bar", () => {
    const [min, max] = barBounds(33, 43, 60);
    expect(min).toBeLessThanOrEqual(33);
    expect(max).toBeGreaterThanOrEqual(60);
  });
});
