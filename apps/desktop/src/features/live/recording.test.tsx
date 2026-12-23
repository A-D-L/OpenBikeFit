import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";

import "../../i18n";
import type { JobOut, RecordingOut } from "../../shared/api/types";
import { BikeMode } from "./BikeMode";
import {
  clock,
  countdownSeconds,
  isActive,
  loadStartDelay,
  saveStartDelay,
  START_DELAY_S,
} from "./recording";
import { RecordingPanel, type RecordingActions } from "./RecordingPanel";

const base: RecordingOut = {
  state: "idle",
  auto_start: true,
  duration_s: 30,
  elapsed_s: 0,
  delay_s: 10,
  starts_in_s: null,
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

function show(recording: RecordingOut | null, job: JobOut | null = null, startDelay = 10) {
  const a = actions();
  render(
    <MemoryRouter>
      <RecordingPanel recording={recording} job={job} actions={a} startDelay={startDelay} />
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
    expect(isActive("countdown")).toBe(true);
  });

  it("rounds the start delay up, never showing 0 while counting", () => {
    expect(countdownSeconds(6.2)).toBe(7);
    expect(countdownSeconds(7)).toBe(7);
    expect(countdownSeconds(0.3)).toBe(1);
    expect(countdownSeconds(0)).toBe(1);
    expect(countdownSeconds(null)).toBe(1);
  });

  it("remembers the start delay, 10 s by default", () => {
    window.localStorage.clear();
    expect(loadStartDelay()).toBe(START_DELAY_S);
    saveStartDelay(5);
    expect(loadStartDelay()).toBe(5);
    saveStartDelay(0);
    expect(loadStartDelay()).toBe(0);
    for (const stored of ["abc", "7", ""]) {
      window.localStorage.setItem("obf.recordDelay", stored);
      expect(loadStartDelay()).toBe(START_DELAY_S);
    }
    window.localStorage.clear();
  });

  it("arms, then waits for a steady cadence", () => {
    const a = show(null);
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer la mesure de référence (30 s)" }));
    expect(a.onArm).toHaveBeenCalledOnce();
    expect(screen.getByText("Départ après 10 s pour vous installer · Espace")).toBeInTheDocument();
  });

  it("offers Space when there is no start delay", () => {
    show(null, null, 0);
    expect(screen.getByText("Espace : enregistrer la mesure de référence")).toBeInTheDocument();
  });

  it("counts down the start delay, then waits for the cadence", () => {
    const a = show({ ...base, state: "countdown", starts_in_s: 6.2 });
    expect(screen.getByRole("heading", { name: "Installez-vous sur le vélo" })).toBeInTheDocument();
    expect(screen.getByTestId("countdown")).toHaveTextContent("7");
    expect(screen.getByText(/démarre seul après 5 s de cadence stable/)).toBeInTheDocument();
    expect(screen.getByText("Espace : annuler")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Démarrer maintenant" }));
    expect(a.onStartNow).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    expect(a.onCancel).toHaveBeenCalledOnce();
  });

  it("says a manual start follows the start delay at once", () => {
    show({ ...base, state: "countdown", auto_start: false, starts_in_s: 2 });
    expect(screen.getByText("Ensuite, l'enregistrement démarre aussitôt.")).toBeInTheDocument();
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
      kind: "analysis",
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

  it("says an analysis was stopped and offers a new recording", () => {
    const job: JobOut = { id: "j", kind: "analysis", status: "cancelled", progress: 0.4 };
    show({ ...base, state: "submitted", job_id: "j" }, job);
    expect(screen.getByRole("heading", { name: "Analyse arrêtée" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Nouvel enregistrement" })).toBeInTheDocument();
  });

  it("explains a recording that was too short", () => {
    show({ ...base, state: "failed", error: "recording_too_short" });
    expect(screen.getByRole("alert")).toHaveTextContent("trop court");
  });

  it("explains a recording that lost too many images", () => {
    show({ ...base, state: "failed", error: "recording_incomplete" });
    expect(screen.getByRole("alert")).toHaveTextContent("Gardez le téléphone");
  });

  it("shows an error it has no text for as it came", () => {
    show({ ...base, state: "failed", error: "disk full" });
    expect(screen.getByRole("alert")).toHaveTextContent("disk full");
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

  it("counts down the start delay in bike mode", () => {
    const onCancel = vi.fn();
    render(
      <BikeMode
        summary={null}
        recording={{ ...base, state: "countdown", starts_in_s: 6.2 }}
        onExit={vi.fn()}
        onCancel={onCancel}
      />,
    );
    const band = screen.getByTestId("bike-countdown");
    expect(within(band).getByText("Départ dans")).toBeInTheDocument();
    expect(within(band).getByRole("timer")).toHaveTextContent("7");
    expect(screen.getByTestId("bike-recording")).toHaveTextContent("Départ dans 7 s");
    fireEvent.click(screen.getByRole("button", { name: "Annuler le départ" }));
    expect(onCancel).toHaveBeenCalledOnce();
  });

  it("keeps a band in bike mode while waiting for the cadence", () => {
    render(<BikeMode summary={null} recording={{ ...base, state: "armed" }} onExit={vi.fn()} />);
    expect(screen.getByTestId("bike-countdown")).toHaveTextContent("Pédalez régulièrement");
    expect(screen.queryByRole("button", { name: "Annuler le départ" })).not.toBeInTheDocument();
  });
});
