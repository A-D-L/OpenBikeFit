import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { App } from "../../App";
import type { JobOut } from "../../shared/api/types";
import { fakeEngine, SESSION } from "../../test/fakeEngine";

const LIVE: JobOut = {
  id: "j1",
  status: "running",
  progress: 0.42,
  kind: "analysis",
  source: "live",
  name: null,
  error: null,
  session_id: null,
  capture_id: null,
};
const FILE: JobOut = { ...LIVE, id: "j2", source: "file", name: "sortie.mp4" };

/** An engine whose jobs obey: pause, resume and cancel change what GET /jobs answers. */
function engineWith(jobs: JobOut[]) {
  const state = { jobs, ended: null as JobOut | null };
  const set = (change: Partial<JobOut>) => () => {
    state.jobs = state.jobs.map((j) => (j.id === "j1" ? { ...j, ...change } : j));
    return { status: 200, body: state.jobs[0] };
  };
  const fake = fakeEngine({
    "GET /jobs": () => ({ status: 200, body: state.jobs }),
    "GET /jobs/j1": () => ({ status: 200, body: state.ended ?? state.jobs[0] }),
    "POST /jobs/j1/pause": set({ status: "paused" }),
    "POST /jobs/j1/resume": set({ status: "running" }),
    "POST /jobs/j1/cancel": () => {
      const cancelled: JobOut = { ...LIVE, status: "cancelled" };
      state.ended = cancelled;
      state.jobs = [];
      return { status: 200, body: cancelled };
    },
  });
  return { ...fake, state };
}

describe("AnalysisBar", () => {
  it.each(["/", "/bikes", "/settings"])("shows the analysis in progress on %s", async (path) => {
    const { client } = engineWith([LIVE, FILE]);
    render(<App client={client} initialPath={path} />);
    const bar = await screen.findByTestId("job-bar");
    expect(bar).toHaveTextContent("Analyse de l'enregistrement");
    expect(bar).toHaveTextContent("42 %");
    expect(bar).toHaveTextContent("1 en attente");
  });

  it("stays out of the way when nothing runs", async () => {
    const { client, calls } = engineWith([]);
    render(<App client={client} initialPath="/bikes" />);
    await waitFor(() => {
      expect(calls.some((c) => c.path === "/jobs")).toBe(true);
    });
    expect(screen.queryByTestId("job-bar")).not.toBeInTheDocument();
  });

  it("pauses and resumes", async () => {
    const { client } = engineWith([LIVE]);
    render(<App client={client} initialPath="/bikes" />);
    fireEvent.click(await screen.findByRole("button", { name: "Pause" }));
    expect(await screen.findByText("En pause à 42 %")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reprendre" }));
    expect(await screen.findByRole("button", { name: "Pause" })).toBeInTheDocument();
  });

  it("asks before it stops, saying what is lost", async () => {
    const { client, calls } = engineWith([LIVE]);
    const cancelled = () => calls.some((c) => c.path === "/jobs/j1/cancel");
    render(<App client={client} initialPath="/bikes" />);
    fireEvent.click(await screen.findByRole("button", { name: "Arrêter" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent("L'enregistrement sera supprimé");
    fireEvent.click(screen.getByRole("button", { name: "Continuer l'analyse" }));
    expect(cancelled()).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Arrêter" }));
    fireEvent.click(screen.getByRole("button", { name: "Oui, arrêter" }));
    await waitFor(() => {
      expect(screen.queryByTestId("job-bar")).not.toBeInTheDocument();
    });
    expect(cancelled()).toBe(true);
  });

  it("names an imported file and says it is safe", async () => {
    const { client } = engineWith([FILE]);
    render(<App client={client} initialPath="/bikes" />);
    expect(await screen.findByTestId("job-bar")).toHaveTextContent("Analyse de sortie.mp4");
    fireEvent.click(screen.getByRole("button", { name: "Arrêter" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent("n'est pas touché");
  });

  it("leads to the report once done", async () => {
    const { client, state } = engineWith([LIVE]);
    render(<App client={client} initialPath="/bikes" />);
    await screen.findByText("42 %");
    state.ended = { ...LIVE, status: "done", progress: 1, session_id: SESSION.session.id };
    state.jobs = [];
    const link = await screen.findByRole("link", { name: "Voir le rapport →" }, { timeout: 3000 });
    expect(screen.getByTestId("job-end")).toHaveTextContent("Analyse terminée");
    fireEvent.click(link);
    expect(await screen.findByRole("button", { name: "Renommer" })).toBeInTheDocument();
    expect(screen.queryByTestId("job-end")).not.toBeInTheDocument();
  });

  it("offers the report while the video to replay is still being prepared", async () => {
    const { client, state } = engineWith([LIVE]);
    render(<App client={client} initialPath="/bikes" />);
    await screen.findByText("42 %");
    state.ended = { ...LIVE, status: "done", progress: 1, session_id: SESSION.session.id };
    state.jobs = [{ ...LIVE, id: "copy", kind: "playback", source: null, progress: 0.1 }];
    expect(
      await screen.findByRole("link", { name: "Voir le rapport →" }, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("job-bar")).toHaveTextContent("Préparation de la vidéo à rejouer");
  });

  it("leaves the job to the Analyse page, which lists it with the same buttons", async () => {
    const { client, state, calls } = engineWith([
      { ...LIVE, view: "left" },
      { ...FILE, status: "queued", progress: 0, view: "right" },
    ]);
    render(<App client={client} initialPath="/analyses" />);
    const [current, waiting] = await screen.findAllByTestId("job-row");
    expect(screen.queryByTestId("job-bar")).not.toBeInTheDocument();
    expect(current).toHaveTextContent("Enregistrement en direct");
    expect(current).toHaveTextContent("Gauche · 42 %");
    expect(waiting).toHaveTextContent("sortie.mp4");
    expect(waiting).toHaveTextContent("Droite · En attente");
    // A waiting file loses nothing: removed without asking.
    fireEvent.click(screen.getByRole("button", { name: "Retirer" }));
    await waitFor(() => {
      expect(calls.some((c) => c.path === "/jobs/j2/cancel")).toBe(true);
    });
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect(await screen.findByText("En pause à 42 %")).toBeInTheDocument();
    // How it ended is still said here.
    state.ended = { ...LIVE, status: "failed", error: "no rider" };
    state.jobs = [];
    expect(
      await screen.findByText("L'analyse a échoué : no rider", {}, { timeout: 3000 }),
    ).toBeInTheDocument();
  });

  it("says why an analysis failed", async () => {
    const { client, state } = engineWith([LIVE]);
    render(<App client={client} initialPath="/bikes" />);
    await screen.findByText("42 %");
    state.ended = { ...LIVE, status: "failed", error: "no rider" };
    state.jobs = [];
    expect(
      await screen.findByText("L'analyse a échoué : no rider", {}, { timeout: 3000 }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Fermer" }));
    expect(screen.queryByTestId("job-end")).not.toBeInTheDocument();
  });
});
