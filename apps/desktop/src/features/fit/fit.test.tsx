import { fireEvent, render, screen, within } from "@testing-library/react";

import { App } from "../../App";
import type { SymptomReportIO } from "../../shared/api/types";
import { ADVICE, fakeEngine, SESSION } from "../../test/fakeEngine";
import { hypothesesFor, stepText, toggle } from "./fit";

const SESSION_PATH = `/sessions/${SESSION.session.id}`;

describe("fit helpers", () => {
  it("writes plan steps with their amount", () => {
    const [first, second] = ADVICE.plan;
    if (!first || !second) throw new Error("fixture");
    expect(stepText(first)).toEqual({ key: "fit.adjust.saddle_up", values: { amount: "6 mm" } });
    expect(stepText({ ...second, step: 0, unit: "" }).values.amount).toBe("");
  });

  it("puts the measured causes first", () => {
    const sorted = hypothesesFor([...ADVICE.hypotheses].reverse(), 0);
    expect(sorted.map((h) => h.support)).toEqual(["supported", "untested"]);
  });

  it("toggles checkbox values", () => {
    expect(toggle(["a"], "b", true)).toEqual(["a", "b"]);
    expect(toggle(["a", "b"], "a", false)).toEqual(["b"]);
    expect(toggle(undefined, "a", false)).toEqual([]);
  });
});

describe("complete review", () => {
  it("shows the plan from symptoms and measures", async () => {
    const { client } = fakeEngine();
    render(<App client={client} initialPath={SESSION_PATH} />);
    const review = await screen.findByTestId("fit-review");
    const plan = await within(review).findByTestId("plan");
    expect(plan).toHaveTextContent("Maintenant");
    expect(plan).toHaveTextContent("Monter la selle 6 mm");
    expect(plan).toHaveTextContent("appuyé par la mesure");
    expect(plan).toHaveTextContent("Taquet à l'angle naturel du pied (par 2 deg)");
    expect(within(review).getByTestId("hypotheses-0")).toHaveTextContent("Mesure : oui");
    expect(review).toHaveTextContent("Une vue de face permettrait");
    expect(within(review).getByTestId("fit-safety")).toHaveTextContent(
      "OpenBikeFit ne pose pas de diagnostic",
    );
  });

  it("asks the questionnaire first and saves it", async () => {
    let saved: SymptomReportIO = { symptoms: [] };
    const { client, calls } = fakeEngine({
      [`GET ${SESSION_PATH}/symptoms`]: () => ({ status: 200, body: saved }),
      [`PUT ${SESSION_PATH}/symptoms`]: (body) => {
        saved = body as SymptomReportIO;
        return { status: 204 };
      },
    });
    render(<App client={client} initialPath={SESSION_PATH} />);
    const form = await screen.findByTestId("symptom-form");
    fireEvent.click(within(form).getByRole("button", { name: "+ Ajouter un symptôme" }));
    const symptom = within(form).getByTestId("symptom-0");
    fireEvent.change(within(symptom).getByLabelText("Où"), { target: { value: "low_back" } });
    fireEvent.click(within(symptom).getByLabelText("sorties longues"));
    fireEvent.click(within(form).getByLabelText("Taquets"));
    fireEvent.click(within(form).getByRole("button", { name: "Enregistrer et voir le conseil" }));

    expect(await screen.findByTestId("fit-advice")).toBeInTheDocument();
    const put = calls.find((c) => c.method === "PUT");
    expect(put?.body).toMatchObject({
      symptoms: [{ zone: "low_back", triggers: ["long_rides"] }],
      recent_changes: ["cleats"],
    });
  });

  it("sends the rider to a professional on a red flag", async () => {
    const { client } = fakeEngine({
      [`GET ${SESSION_PATH}/advice`]: () => ({
        status: 200,
        body: { ...ADVICE, referral: true, plan: [], hypotheses: [] },
      }),
    });
    render(<App client={client} initialPath={SESSION_PATH} />);
    expect(await screen.findByTestId("referral")).toHaveTextContent(
      "Consultez un professionnel de santé",
    );
    expect(screen.queryByTestId("plan")).not.toBeInTheDocument();
  });

  it("changes approach and re-asks the engine", async () => {
    const { client, calls } = fakeEngine();
    render(<App client={client} initialPath={SESSION_PATH} />);
    const review = await screen.findByTestId("fit-review");
    await within(review).findByTestId("plan");
    const select = within(review).getByLabelText("Approche");
    const other = [...(select as HTMLSelectElement).options].find(
      (o) => o.value !== "road-endurance",
    );
    if (!other) throw new Error("only one profile in the fixtures");
    fireEvent.change(select, { target: { value: other.value } });
    await within(review).findByTestId("plan");
    expect(calls.some((c) => c.path.endsWith("/advice") && c.method === "GET")).toBe(true);
  });
});
