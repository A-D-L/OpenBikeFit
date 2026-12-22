import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";

import "../../i18n";
import type { JobOut, RecordingOut } from "../../shared/api/types";
import { BikeMode } from "./BikeMode";
import { clock, isActive } from "./recording";
import { RecordingPanel, type RecordingActions } from "./RecordingPanel";

const base: RecordingOut = {
  state: "idle",
  auto_start: true,
  duration_s: 30,
  elapsed_s: 0,
  frames: 0,
  cadence_rpm: 88,
  job_id: null,
  error: null,
};

function actions(): RecordingActions {
  return {
    onArm: vi.fn(),
    onStartNow: vi.fn(),
    onStop: vi.fn(),
    onRestart: vi.fn(),
    onCancel: vi.fn(),
  };
}

function show(recording: RecordingOut | null, job: JobOut | null = null) {
  const a = actions();
  render(
    <MemoryRouter>
      <RecordingPanel recording={recording} job={job} actions={a} />
    </MemoryRouter>,
  );
  return a;
}

describe("reference recording", () => {
  it("formats the clock and knows when the rider is on the bike", () => {
    expect(clock(19.7)).toBe("0:19");
    expect(clock(75)).toBe("1:15");
    expect(isActive("armed")).toBe(true);
    expect(isActive("submitted")).toBe(false);
  });

  it("arms, then waits for a steady cadence", () => {
    const a = show(null);
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer la mesure de référence (30 s)" }));
    expect(a.onArm).toHaveBeenCalledOnce();
  });

  it("shows the waiting state with a manual start", () => {
    const a = show({ ...base, state: "armed" });
    expect(screen.getByText(/démarre seul après 5 s de cadence stable/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Démarrer maintenant" }));
    expect(a.onStartNow).toHaveBeenCalledOnce();
  });

  it("counts the recording and lets the rider restart", () => {
    const a = show({ ...base, state: "recording", elapsed_s: 19.2 });
    expect(screen.getByTestId("recording")).toHaveTextContent("REC 0:19 / 0:30");
    fireEvent.click(screen.getByRole("button", { name: "Arrêter et recommencer" }));
    expect(a.onRestart).toHaveBeenCalledOnce();
  });

  it("follows the reference analysis to the report", () => {
    const job: JobOut = {
      id: "j",
      status: "done",
      progress: 1,
      error: null,
      session_id: "s1",
      capture_id: "c1",
    };
    show({ ...base, state: "submitted", job_id: "j" }, job);
    expect(screen.getByRole("heading", { name: "Analyse terminée" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Voir le rapport →" })).toHaveAttribute(
      "href",
      "/sessions/s1",
    );
  });

  it("explains a recording that was too short", () => {
    show({ ...base, state: "failed", error: "recording too short (4 s, at least 10 s)" });
    expect(screen.getByRole("alert")).toHaveTextContent("too short");
  });

  it("shows the recording in bike mode", () => {
    render(
      <BikeMode
        summary={null}
        recording={{ ...base, state: "recording", elapsed_s: 5 }}
        onExit={vi.fn()}
      />,
    );
    expect(screen.getByTestId("bike-recording")).toHaveTextContent("REC 0:05 / 0:30");
  });
});
