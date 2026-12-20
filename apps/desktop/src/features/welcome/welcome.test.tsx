import { fireEvent, render, screen } from "@testing-library/react";

import { App } from "../../App";
import { fakeEngine, MODEL } from "../../test/fakeEngine";

const empty = () => ({ status: 200, body: [] });

describe("first launch", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("welcomes a new rider and downloads the pose model", async () => {
    let model = { ...MODEL, installed: false };
    const { client, calls } = fakeEngine({
      "GET /sessions": empty,
      "GET /bikes": empty,
      "GET /models": () => ({ status: 200, body: [model] }),
      [`POST /models/${MODEL.id}/install`]: () => {
        model = { ...model, installing: true, install_progress: 0.4 };
        return { status: 202 };
      },
    });
    render(<App client={client} />);
    expect(await screen.findByRole("heading", { name: "Bienvenue dans OpenBikeFit" })).toBeInTheDocument();
    expect(await screen.findByTestId("hardware")).toHaveTextContent("Moteur d'analyse prêt · CPU");
    fireEvent.click(await screen.findByRole("button", { name: /Télécharger le modèle de pose \(49,7 Mo\)/ }));
    expect(await screen.findByText("Téléchargement du modèle de pose… 40 %")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.path === `/models/${MODEL.id}/install`)).toBe(true);
    model = { ...model, installing: false, install_progress: null, installed: true };
    expect(
      await screen.findByText(`✓ Modèle de pose installé (${MODEL.id})`, {}, { timeout: 3000 }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("link", { name: "Passer" }));
    expect(await screen.findByRole("heading", { name: "Accueil" })).toBeInTheDocument();
  });

  it("explains a failed download and offers to retry", async () => {
    const { client } = fakeEngine({
      "GET /sessions": empty,
      "GET /bikes": empty,
      "GET /models": () => ({
        status: 200,
        body: [{ ...MODEL, installed: false, install_error: "sha256 mismatch" }],
      }),
    });
    render(<App client={client} initialPath="/welcome" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("sha256 mismatch");
    expect(screen.getByRole("button", { name: "Réessayer le téléchargement" })).toBeInTheDocument();
  });

  it("is skipped once the rider has data", async () => {
    const { client } = fakeEngine();
    render(<App client={client} />);
    expect(await screen.findByRole("heading", { name: "Accueil" })).toBeInTheDocument();
  });
});
