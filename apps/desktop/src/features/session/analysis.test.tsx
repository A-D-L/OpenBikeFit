import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { App } from "../../App";
import { formatStamp } from "../../shared/format";
import { BIKES, fakeEngine, SESSION } from "../../test/fakeEngine";

const ID = SESSION.session.id;
const PAGE = `/sessions/${ID}`;

function put(calls: ReturnType<typeof fakeEngine>["calls"], field: string): unknown {
  return calls.find((c) => c.method === "PUT" && c.path === `/sessions/${ID}/${field}`)?.body;
}

describe("an analysis", () => {
  it("is titled with its local date and time until renamed", async () => {
    const { client, calls } = fakeEngine();
    render(<App client={client} initialPath={PAGE} />);
    const title = `Analyse ${formatStamp(SESSION.session.created_at)}`;
    expect(await screen.findByRole("heading", { level: 1, name: title })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Renommer" }));
    const input = screen.getByLabelText(/Titre de l'analyse/);
    expect(input).toHaveValue(title);
    fireEvent.change(input, { target: { value: "Prolongateurs" } });
    const form = input.closest("form");
    if (!form) throw new Error("no form");
    fireEvent.click(within(form).getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => {
      expect(put(calls, "title")).toEqual({ title: "Prolongateurs" });
    });
  });

  it("goes back to the default title when the field is cleared", async () => {
    const { client, calls } = fakeEngine();
    render(<App client={client} initialPath={PAGE} />);
    fireEvent.click(await screen.findByRole("button", { name: "Renommer" }));
    const input = screen.getByLabelText(/Titre de l'analyse/);
    fireEvent.change(input, { target: { value: "   " } });
    const form = input.closest("form");
    if (!form) throw new Error("no form");
    fireEvent.click(within(form).getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => {
      expect(put(calls, "title")).toEqual({ title: null });
    });
  });

  it("folds the measures without a target away, with their own unit", async () => {
    const { client } = fakeEngine();
    render(<App client={client} initialPath={PAGE} />);
    const more = await screen.findByTestId("more-measures");
    expect(more).not.toHaveAttribute("open");
    expect(within(more).getByText("5 mesures de plus")).toBeInTheDocument();
    expect(within(more).getByTestId("info-hip_vertical_travel")).toHaveTextContent("0 mm");
    // The reach stays in view, for information only.
    expect(within(more).queryByTestId("info-shoulder_angle")).toBeNull();
    expect(screen.getByTestId("info-shoulder_angle")).toHaveTextContent("Information");
  });

  it("shows its bike, its settings and the before / after", async () => {
    const { client } = fakeEngine();
    render(<App client={client} initialPath={PAGE} />);
    const card = await screen.findByTestId("bike-settings");
    await waitFor(() => {
      expect(within(card).getByRole("combobox")).toHaveValue(BIKES[0]?.id);
    });
    expect(within(card).getByText(/Hauteur de selle 726 mm/)).toBeInTheDocument();
    const comparison = within(card).getByTestId("comparison");
    expect(comparison).toHaveTextContent("Depuis l'analyse précédente");
    expect(within(comparison).getByText(/Hauteur de selle \+6\.0 mm/)).toBeInTheDocument();
    expect(screen.getByTestId("report-context")).toHaveTextContent("Route · Gauche");
  });

  it("can be detached from its bike", async () => {
    const { client, calls } = fakeEngine();
    render(<App client={client} initialPath={PAGE} />);
    const card = await screen.findByTestId("bike-settings");
    const select = within(card).getByRole("combobox");
    await waitFor(() => {
      expect(select).toHaveValue(BIKES[0]?.id);
    });
    fireEvent.change(select, { target: { value: "" } });
    await waitFor(() => {
      expect(put(calls, "bike")).toEqual({ bike_id: null });
    });
  });

  it("edits its settings starting from the recorded ones", async () => {
    const { client, calls } = fakeEngine();
    render(<App client={client} initialPath={PAGE} />);
    fireEvent.click(await screen.findByRole("button", { name: "Modifier les réglages" }));
    const height = await screen.findByLabelText("Hauteur de selle (mm)");
    expect(height).toHaveValue("726");
    fireEvent.change(height, { target: { value: "729" } });
    const form = height.closest("form");
    if (!form) throw new Error("no form");
    fireEvent.click(within(form).getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => {
      expect(put(calls, "settings")).toEqual({
        settings: { saddle_height: 729, crank_length: 172.5 },
      });
    });
  });

  it("says when the hidden leg was measured, and puts it right", async () => {
    const [first, ...others] = SESSION.captures;
    if (!first?.analysis) throw new Error("fixture without analysis");
    let filmed = { ...first, filmed_side: "right" as const };
    const { client, calls } = fakeEngine({
      [`GET /sessions/${ID}`]: () => ({
        status: 200,
        body: { ...SESSION, captures: [filmed, ...others] },
      }),
      [`POST /captures/${first.id}/reanalyze`]: () => {
        if (first.analysis) filmed = { ...filmed, analysis: { ...first.analysis, side: "right" } };
        return { status: 200, body: filmed.analysis };
      },
    });
    render(<App client={client} initialPath={PAGE} />);
    const notice = await screen.findByTestId("wrong-side");
    expect(notice).toHaveTextContent("a mesuré la jambe gauche, cachée par l'autre");
    expect(notice).toHaveTextContent("La vidéo montre votre côté droit.");
    fireEvent.click(screen.getByRole("button", { name: "Mesurer le côté droit" }));
    await waitFor(() => {
      expect(screen.queryByTestId("wrong-side")).not.toBeInTheDocument();
    });
    expect(calls.find((c) => c.path === `/captures/${first.id}/reanalyze`)?.body).toEqual({
      side: "right",
    });
  });
});
