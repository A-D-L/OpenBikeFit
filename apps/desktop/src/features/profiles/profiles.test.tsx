import { fireEvent, render, screen, within } from "@testing-library/react";

import { App } from "../../App";
import { jointAngle } from "../../shared/overlay/skeleton";
import { fakeEngine, PROFILES } from "../../test/fakeEngine";
import { type P, posture } from "./posture";
import { commonScale, rangedMetrics } from "./scale";

const point = (p: P) => ({ ...p, conf: 1 });
const angle = (a: P, b: P, c: P) => jointAngle(point(a), point(b), point(c)) ?? NaN;

describe("profile helpers", () => {
  it.each(PROFILES.map((p) => [p.id, p] as const))("draws %s in its own ranges", (_, profile) => {
    const p = posture(profile.ranges);
    const inside = (metric: string, value: number) => {
      const range = profile.ranges[metric];
      expect(value).toBeGreaterThan(range?.low ?? 0);
      expect(value).toBeLessThan(range?.high ?? 0);
    };
    inside("knee_bdc_flexion", 180 - angle(p.hip, p.knee, p.ankle));
    inside("elbow_flexion", 180 - angle(p.shoulder, p.elbow, p.wrist));
    inside(
      "back_angle",
      (Math.atan2(p.hip.y - p.shoulder.y, p.shoulder.x - p.hip.x) * 180) / Math.PI,
    );
  });

  it("puts every profile on the same scale", () => {
    for (const metric of rangedMetrics(PROFILES)) {
      const [min, max] = commonScale(PROFILES, metric);
      for (const p of PROFILES) {
        const range = p.ranges[metric];
        if (!range) continue;
        expect(range.low).toBeGreaterThanOrEqual(min);
        expect(range.high).toBeLessThanOrEqual(max);
      }
    }
    expect(commonScale([], "back_angle")).toEqual([0, 10]);
  });
});

describe("profiles page", () => {
  it("shows one profile at a time, its sources on demand", async () => {
    const { client } = fakeEngine();
    render(<App client={client} initialPath="/profiles" />);
    const card = await screen.findByTestId("profile");
    expect(within(card).getByRole("heading", { name: "Route, endurance" })).toBeInTheDocument();
    expect(card).toHaveTextContent("Preuve : études");
    expect(screen.getByTestId("range-knee_bdc_flexion")).toHaveTextContent("33–43°");
    expect(screen.getByTestId("range-knee_bdc_flexion")).not.toHaveAttribute("open");

    fireEvent.click(screen.getByRole("button", { name: "Stabilité du bassin (Hogg)" }));
    expect(screen.getByTestId("profile")).toHaveTextContent("Demande aussi une vue de dos");
    expect(screen.getByTestId("profile")).toHaveTextContent("Preuve : pratique de terrain");
  });

  it("compares a measure, then opens a profile", async () => {
    const { client } = fakeEngine();
    render(<App client={client} initialPath="/profiles" />);
    fireEvent.click(await screen.findByRole("button", { name: "Comparer" }));
    fireEvent.click(screen.getByRole("button", { name: "Angle du dos" }));
    const table = screen.getByTestId("compare");
    expect(within(table).getAllByRole("listitem")).toHaveLength(PROFILES.length);
    expect(table).toHaveTextContent("10–30°");
    fireEvent.click(within(table).getByRole("button", { name: "Aéro (CLM, triathlon)" }));
    expect(screen.getByRole("heading", { name: "Aéro (CLM, triathlon)" })).toBeInTheDocument();
  });

  it("left the settings, which keep the models", async () => {
    const { client } = fakeEngine();
    render(<App client={client} initialPath="/settings" />);
    expect(await screen.findByText("rtmpose-m-halpe26")).toBeInTheDocument();
    expect(screen.queryByText("Route, endurance")).not.toBeInTheDocument();
  });
});
