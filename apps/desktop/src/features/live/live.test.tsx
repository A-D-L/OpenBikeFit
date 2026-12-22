import { fireEvent, render, screen } from "@testing-library/react";
import { vi } from "vitest";

import "../../i18n";
import { BikeMode } from "./BikeMode";
import { LiveSummaryView } from "./LiveSummaryView";
import { liveValue, RollingSeries, type LiveSummary } from "./summary";

const SUMMARY: LiveSummary = {
  side: "left",
  window_s: 10,
  strokes: 15,
  cadence_rpm: 88,
  quality_score: 0.82,
  quality_level: "high",
  metrics: {
    knee_bdc_flexion: { median: 39, sd: 1.4 },
    hip_closed_angle: { median: 47, sd: 0.5 },
    back_angle: { median: 38, sd: 0.4 },
  },
  findings: [
    { metric: "knee_bdc_flexion", value: 39, low: 33, high: 43, verdict: "in_range", distance_to_edge: 4 },
    { metric: "back_angle", value: 38, low: 40, high: 55, verdict: "below", distance_to_edge: -2 },
  ],
};

describe("live summary", () => {
  it("reads a value against its range", () => {
    expect(liveValue(SUMMARY, "knee_bdc_flexion")).toMatchObject({ value: 39, status: "ok", tone: "ok" });
    expect(liveValue(SUMMARY, "back_angle")).toMatchObject({ status: "below", tone: "warn" });
    // No range in the profile: shown, but without a verdict.
    expect(liveValue(SUMMARY, "hip_closed_angle")).toMatchObject({ value: 47, status: "none", tone: "neutral" });
    expect(liveValue(null, "knee_bdc_flexion")).toMatchObject({ value: null, status: "none" });
  });

  it("keeps the last seconds of a series", () => {
    const s = new RollingSeries(2);
    for (let i = 0; i <= 40; i++) s.push(i * 0.1, i);
    expect(s.ts[0]).toBeCloseTo(2.0);
    expect(s.values.at(-1)).toBe(40);
    s.push(0, 1); // the source restarted
    expect(s.ts).toEqual([0]);
  });

  it("shows the live values and waits for strokes", () => {
    const { rerender } = render(<LiveSummaryView summary={null} spark={{ ts: [], values: [] }} />);
    expect(screen.getByText(/En attente de quelques coups de pédale/)).toBeInTheDocument();
    rerender(<LiveSummaryView summary={SUMMARY} spark={{ ts: [0, 1], values: [100, 40] }} />);
    expect(screen.getByTestId("live-knee")).toHaveTextContent("39");
    expect(screen.getByTestId("live-knee")).toHaveTextContent("Dans la plage");
    expect(screen.getByTestId("live-cadence")).toHaveTextContent("88");
    expect(screen.getByTestId("live-back")).toHaveTextContent("Sous la plage · cible 40–55°");
    expect(screen.getByText("15 coups de pédale")).toBeInTheDocument();
  });
});

describe("bike mode", () => {
  it("shows three big values with their status, and Escape leaves", () => {
    const onExit = vi.fn();
    render(<BikeMode summary={SUMMARY} onExit={onExit} />);
    expect(screen.getByTestId("bike-knee_bdc_flexion")).toHaveTextContent("39°");
    expect(screen.getByTestId("bike-knee_bdc_flexion")).toHaveTextContent("BON");
    expect(screen.getByTestId("bike-back_angle")).toHaveTextContent("TROP BAS");
    expect(screen.getByTestId("bike-back_angle")).toHaveClass("tone-warn");
    expect(screen.getByTestId("bike-hip_closed_angle")).toHaveTextContent("47°");
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onExit).toHaveBeenCalledOnce();
  });
});
