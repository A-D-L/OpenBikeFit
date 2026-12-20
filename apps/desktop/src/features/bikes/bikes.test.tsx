import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { App } from "../../App";
import { BIKES, fakeEngine, HISTORY } from "../../test/fakeEngine";
import { parseSettings, settingsToForm, signed } from "./settings";

describe("settings helpers", () => {
  it("parses French decimals and skips empty fields", () => {
    expect(parseSettings({ saddle_height: "726,5", stem_length: " ", spacers: "x" })).toEqual({
      settings: { saddle_height: 726.5 },
      invalid: ["spacers"],
    });
    expect(settingsToForm({ saddle_height: 720 })).toEqual({ saddle_height: "720" });
    expect(signed(6)).toBe("+6");
    expect(signed(-4.25, 1)).toBe("-4.3");
    expect(signed(0)).toBe("0");
  });
});

describe("bikes", () => {
  it("lists bikes and creates one", async () => {
    const { client, calls } = fakeEngine({
      "POST /bikes": (body) => ({
        status: 201,
        body: { id: "b2", name: (body as { name: string }).name, created_at: "", positions: [] },
      }),
    });
    render(<App client={client} initialPath="/bikes" />);
    expect(await screen.findByRole("heading", { name: BIKES[0]?.name })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Nom du vélo"), { target: { value: "Gravel" } });
    fireEvent.click(screen.getByRole("button", { name: "Ajouter le vélo" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.path === "/bikes")).toBe(true);
    });
    expect(calls.find((c) => c.path === "/bikes" && c.method === "POST")?.body).toEqual({
      name: "Gravel",
    });
  });

  it("shows the history of a position with what changed and its effect", async () => {
    const { client } = fakeEngine();
    render(<App client={client} initialPath={`/positions/${HISTORY.position.id}`} />);
    const entries = await screen.findAllByTestId("history-entry");
    expect(entries).toHaveLength(2);
    // Newest first: the saddle went up 6 mm, and the measurements did not really move.
    const newest = entries[0];
    if (!newest) throw new Error("no entry");
    expect(within(newest).getByText(/Hauteur de selle \+6\.0 mm/)).toBeInTheDocument();
    expect(within(newest).getAllByText("Dans l'incertitude").length).toBeGreaterThan(0);
    expect(within(entries[1] ?? newest).getByText("Aucun réglage modifié.")).toBeInTheDocument();
  });

  it("saves a new revision starting from the previous settings", async () => {
    const { client, calls } = fakeEngine({
      [`POST /positions/${HISTORY.position.id}/revisions`]: () => ({ status: 201, body: {} }),
    });
    render(<App client={client} initialPath={`/positions/${HISTORY.position.id}`} />);
    fireEvent.click(await screen.findByRole("button", { name: "Enregistrer de nouveaux réglages" }));
    const height = await screen.findByLabelText("Hauteur de selle (mm)");
    expect(height).toHaveValue("726");
    fireEvent.change(height, { target: { value: "729" } });
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({
        settings: { saddle_height: 729, crank_length: 172.5 },
        note: "",
      });
    });
  });
});
