import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { App } from "../../App";
import type { BikeOut, SessionListItem } from "../../shared/api/types";
import { BIKE_HISTORY, BIKES, fakeEngine, SESSIONS } from "../../test/fakeEngine";
import { defaultBikeId } from "./bikes";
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

describe("defaultBikeId", () => {
  const road: BikeOut = { id: "road", name: "Route", created_at: "2026-12-01T10:00:00Z" };
  const gravel: BikeOut = { id: "gravel", name: "Gravel", created_at: "2026-12-02T10:00:00Z" };
  const [first] = SESSIONS;
  if (!first) throw new Error("fixture without session");
  const on = (bike: BikeOut | null): SessionListItem => ({
    ...first,
    bike: bike && { id: bike.id, name: bike.name },
  });

  it("prefers the requested bike, then the newest analysis's, then the only one", () => {
    expect(defaultBikeId([road, gravel], [on(gravel)], "road")).toBe("road");
    expect(defaultBikeId([road, gravel], [on(null), on(gravel), on(road)], null)).toBe("gravel");
    expect(defaultBikeId([road], [], null)).toBe("road");
    expect(defaultBikeId([road, gravel], [], null)).toBe("");
  });

  it("never picks a bike that no longer exists", () => {
    expect(defaultBikeId([road, gravel], [on(gravel)], "deleted")).toBe("gravel");
    expect(defaultBikeId([road, gravel], [on({ ...gravel, id: "deleted" })], null)).toBe("");
    expect(defaultBikeId([], [on(road)], "road")).toBe("");
  });
});

describe("bikes", () => {
  it("lists bikes with their analyses and creates one", async () => {
    const { client, calls } = fakeEngine({
      "POST /bikes": (body) => ({
        status: 201,
        body: { id: "b2", name: (body as { name: string }).name, created_at: "" },
      }),
    });
    render(<App client={client} initialPath="/bikes" />);
    expect(await screen.findByRole("heading", { name: BIKES[0]?.name })).toBeInTheDocument();
    expect(await screen.findByText(/2 analyses/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Nom du vélo"), { target: { value: "Gravel" } });
    fireEvent.click(screen.getByRole("button", { name: "Ajouter le vélo" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.path === "/bikes")).toBe(true);
    });
    expect(calls.find((c) => c.path === "/bikes" && c.method === "POST")?.body).toEqual({
      name: "Gravel",
    });
  });

  it("shows the analyses of a bike, newest first, with what changed and its effect", async () => {
    const { client } = fakeEngine();
    render(<App client={client} initialPath={`/bikes/${BIKE_HISTORY.bike.id}`} />);
    const cards = await screen.findAllByTestId("bike-analysis");
    expect(cards).toHaveLength(2);
    const [newest, oldest] = cards;
    if (!newest || !oldest) throw new Error("no analysis");
    // The saddle went up 6 mm, and the measurements did not really move.
    expect(within(newest).getByText(/Hauteur de selle \+6\.0 mm/)).toBeInTheDocument();
    expect(within(newest).getAllByText("Dans l'incertitude").length).toBeGreaterThan(0);
    const untitled = /^Analyse \d{4}-\d\d-\d\d \d\d:\d\d$/; // the default title
    expect(within(newest).getByRole("link", { name: untitled })).toBeInTheDocument();
    expect(within(oldest).getByText(/Première analyse/)).toBeInTheDocument();
    const analyze = screen.getAllByRole("link", { name: "Analyser une vidéo" });
    expect(analyze.map((l) => l.getAttribute("href"))).toContain(
      `/analyze?bike=${BIKE_HISTORY.bike.id}`,
    );
  });
});
