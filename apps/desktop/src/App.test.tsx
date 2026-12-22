import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { App } from "./App";
import { parseScale } from "./features/analyze/AnalyzePage";
import { ACCELERATION, BIKES, fakeEngine, SESSION } from "./test/fakeEngine";

describe("App", () => {
  it("shows the home screen and opens the latest report", async () => {
    const { client } = fakeEngine();
    render(<App client={client} />);
    expect(await screen.findByRole("heading", { name: "Accueil" })).toBeInTheDocument();
    const latest = await screen.findByTestId("latest");
    expect(latest).toHaveTextContent("Route");
    expect(latest).toHaveTextContent(/Analyse \d{4}-\d\d-\d\d \d\d:\d\d/);
    expect(await screen.findByTestId("ready")).toHaveTextContent("Moteur 0.1.0");
    expect(screen.getByTestId("ready")).toHaveTextContent("Téléphone non jumelé");
    expect(screen.getByTestId("home-bikes")).toHaveTextContent("Route");
    fireEvent.click(screen.getByRole("link", { name: "Voir le rapport →" }));

    expect(await screen.findByRole("button", { name: "Renommer" })).toBeInTheDocument();
    expect(screen.getByTestId("report-context")).toHaveTextContent("Route · Gauche");
    expect(screen.getByTestId("quality")).toHaveTextContent("Élevée");
    expect(screen.getByTestId("advice")).toHaveTextContent("Gardez la hauteur de selle actuelle");
    expect(screen.getByTestId("finding-knee_bdc_flexion")).toHaveTextContent("Dans la plage");
    // Measures without a target range are shown for information.
    expect(screen.getByTestId("info-hip_closed_angle")).toHaveTextContent("Information");
    expect(screen.getAllByText("Pourquoi ?").length).toBeGreaterThan(3);
    expect(await screen.findByTestId("knee-chart")).toBeInTheDocument();
    expect(screen.getAllByTestId("bdc-point").length).toBeGreaterThan(2);
    expect(screen.getByTestId("provenance")).toHaveTextContent("modèle simulated (00000000…)");
    expect(screen.getByText(/Hauteur de selle 726 mm/)).toBeInTheDocument();
  });

  it("says when the analysis fell back to the CPU and tries the GPU again", async () => {
    const { client, calls } = fakeEngine({
      "GET /acceleration": () => ({
        status: 200,
        body: { ...ACCELERATION, degraded: "crash", crashed_provider: "DmlExecutionProvider" },
      }),
      "POST /acceleration/retry": () => ({ status: 200, body: ACCELERATION }),
    });
    render(<App client={client} />);
    const notice = await screen.findByTestId("gpu-fallback");
    expect(notice).toHaveTextContent("les analyses se font sur le processeur");
    fireEvent.click(screen.getByRole("button", { name: "Réessayer le GPU" }));
    await waitFor(() => expect(screen.queryByTestId("gpu-fallback")).not.toBeInTheDocument());
    expect(calls.some((c) => c.method === "POST" && c.path === "/acceleration/retry")).toBe(true);
  });

  it("explains why there is no advice when the measure is unreliable", async () => {
    const capture = SESSION.captures[0];
    if (!capture?.analysis) throw new Error("fixture without analysis");
    const unreliable = {
      ...SESSION,
      captures: [
        {
          ...capture,
          has_video: false,
          analysis: {
            ...capture.analysis,
            quality: {
              ...capture.analysis.quality,
              level: "low",
              can_recommend: false,
              issues: ["too_few_strokes"],
            },
            recommendations: [],
          },
        },
      ],
    };
    const { client } = fakeEngine({
      [`GET /sessions/${SESSION.session.id}`]: () => ({ status: 200, body: unreliable }),
    });
    render(<App client={client} initialPath={`/sessions/${SESSION.session.id}`} />);
    expect(await screen.findByText(/pas de recommandation/)).toBeInTheDocument();
    expect(screen.getByText(/filmez au moins 30 secondes/)).toBeInTheDocument();
    expect(screen.queryByTestId("advice")).not.toBeInTheDocument();
    expect(screen.getByText(/Vidéo supprimée/)).toBeInTheDocument();
  });

  it("starts an analysis and follows the job to the session", async () => {
    let polls = 0;
    const { client, calls } = fakeEngine({
      "POST /analyses": () => ({ status: 202, body: { id: "j1", status: "queued", progress: 0 } }),
      "GET /jobs/j1": () => {
        polls++;
        return polls < 2
          ? { status: 200, body: { id: "j1", status: "running", progress: 0.5 } }
          : {
              status: 200,
              body: { id: "j1", status: "done", progress: 1, session_id: SESSION.session.id },
            };
      },
    });
    render(<App client={client} initialPath="/analyze" />);
    // The bike of the newest analysis is preselected: the new one is added to it.
    const bike = BIKES[0]?.id;
    await waitFor(() => {
      expect(screen.getByLabelText(/Vélo \(facultatif\)/)).toHaveValue(bike);
    });
    fireEvent.change(await screen.findByPlaceholderText("Chemin complet de la vidéo"), {
      target: { value: "C:/videos/profil.mp4" },
    });
    fireEvent.change(screen.getByLabelText(/Échelle/), { target: { value: "0,5" } });
    fireEvent.click(screen.getByRole("button", { name: "Lancer l'analyse" }));
    expect(await screen.findByText("Fiabilité de la mesure", {}, { timeout: 3000 })).toBeVisible();
    const post = calls.find((c) => c.method === "POST");
    expect(post?.body).toMatchObject({
      video_path: "C:/videos/profil.mp4",
      mm_per_px: 0.5,
      view: "left",
      keep_video: true,
      bike_id: bike,
    });
  });

  it("adds the analysis to the bike in the link, or none", async () => {
    const gravel = { id: "gravel", name: "Gravel", created_at: "2026-12-02T10:00:00Z" };
    const { client, calls } = fakeEngine({
      "GET /bikes": () => ({ status: 200, body: [...BIKES, gravel] }),
      "POST /analyses": () => ({ status: 202, body: { id: "j1", status: "queued", progress: 0 } }),
    });
    render(<App client={client} initialPath="/analyze?bike=gravel" />);
    const select = screen.getByLabelText(/Vélo \(facultatif\)/);
    await waitFor(() => {
      expect(select).toHaveValue("gravel");
    });
    fireEvent.change(select, { target: { value: "" } }); // the rider's choice wins
    fireEvent.change(screen.getByPlaceholderText("Chemin complet de la vidéo"), {
      target: { value: "C:/videos/profil.mp4" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Lancer l'analyse" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ bike_id: null });
    });
  });

  it("adds a view to an existing analysis without choosing a bike", async () => {
    const { client, calls } = fakeEngine({
      "POST /analyses": () => ({ status: 202, body: { id: "j1", status: "queued", progress: 0 } }),
    });
    render(<App client={client} initialPath={`/analyze?session=${SESSION.session.id}`} />);
    fireEvent.change(await screen.findByPlaceholderText("Chemin complet de la vidéo"), {
      target: { value: "C:/videos/droite.mp4" },
    });
    expect(screen.queryByLabelText(/Vélo \(facultatif\)/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Lancer l'analyse" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({
        session_id: SESSION.session.id,
        bike_id: null,
      });
    });
  });

  it("shows a help message when the engine is not configured", async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Le moteur d'analyse ne répond pas.");
    });
  });
});

describe("parseScale", () => {
  it("accepts French decimals and rejects nonsense", () => {
    expect(parseScale("0,42")).toBe(0.42);
    expect(parseScale("")).toBeNull();
    expect(parseScale("-1")).toBeNull();
    expect(parseScale("abc")).toBeNull();
  });
});
