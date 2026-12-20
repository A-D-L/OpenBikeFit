import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { App } from "./App";
import { parseScale } from "./features/analyze/AnalyzePage";
import { fakeEngine, SESSION } from "./test/fakeEngine";

describe("App", () => {
  it("lists sessions and opens one", async () => {
    const { client } = fakeEngine();
    render(<App client={client} />);
    expect(await screen.findByRole("heading", { name: "Séances" })).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("link", { name: "Ouvrir" }));
    expect(await screen.findByText("Fiabilité de la mesure")).toBeInTheDocument();
    expect(screen.getByText("Élevée")).toBeInTheDocument();
    expect(screen.getByTestId("advice")).toHaveTextContent("Gardez la hauteur de selle actuelle");
    expect(screen.getByTestId("finding-knee_bdc_flexion")).toHaveTextContent("Dans la plage");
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
