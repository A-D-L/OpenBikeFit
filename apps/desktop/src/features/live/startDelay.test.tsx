import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { App } from "../../App";
import type { LiveStatusOut, RecordingOut } from "../../shared/api/types";
import { BIKES, fakeEngine } from "../../test/fakeEngine";
import { loadStartDelay } from "./recording";

// No preview socket in these tests: live mode only has to start.
vi.mock("../../shared/api/ws", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../shared/api/ws")>()),
  subscribePreview: () => ({ close: () => undefined }),
}));

const IDLE: RecordingOut = {
  state: "idle",
  auto_start: false,
  duration_s: 30,
  elapsed_s: 0,
  delay_s: 0,
  starts_in_s: null,
  frames: 0,
  cadence_rpm: null,
  job_id: null,
  error: null,
};

function live(recording: RecordingOut): LiveStatusOut {
  return {
    running: true,
    source: "webcam:0",
    captured: 0,
    processed: 0,
    dropped: 0,
    errors: 0,
    recording,
  };
}

const COUNTDOWN = live({ ...IDLE, state: "countdown", auto_start: true, delay_s: 5, starts_in_s: 4.4 });

describe("start delay of the reference recording", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("arms with the chosen delay and remembers it", async () => {
    let current = live(IDLE); // what GET /live polls
    const { client, calls } = fakeEngine({
      "POST /live/start": () => ({ status: 200, body: current }),
      "GET /live": () => ({ status: 200, body: current }),
      "POST /live/record": () => {
        current = COUNTDOWN;
        return { status: 200, body: current };
      },
    });
    render(<App client={client} initialPath="/analyses/live" />);
    const delay = screen.getByLabelText("Délai avant l'enregistrement");
    expect(delay).toHaveValue("10");
    fireEvent.change(delay, { target: { value: "5" } });
    expect(loadStartDelay()).toBe(5);
    fireEvent.click(screen.getByRole("button", { name: "Démarrer" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "Enregistrer la mesure de référence (30 s)" }),
    );
    expect(await screen.findByTestId("countdown")).toHaveTextContent("5");
    const record = calls.find((c) => c.method === "POST" && c.path === "/live/record");
    // Added to the bike of the newest analysis, preselected.
    expect(record?.body).toMatchObject({ auto_start: true, delay_s: 5, bike_id: BIKES[0]?.id });
  });

  it("cancels the countdown with Space", async () => {
    const { client, calls } = fakeEngine({
      "POST /live/start": () => ({ status: 200, body: COUNTDOWN }),
      "GET /live": () => ({ status: 200, body: COUNTDOWN }),
      "DELETE /live/record": () => ({ status: 200, body: live(IDLE) }),
    });
    render(<App client={client} initialPath="/analyses/live" />);
    fireEvent.click(screen.getByRole("button", { name: "Démarrer" }));
    await screen.findByTestId("countdown");
    fireEvent.keyDown(document.body, { key: " " });
    await waitFor(() => {
      expect(calls.some((c) => c.method === "DELETE" && c.path === "/live/record")).toBe(true);
    });
    expect(calls.some((c) => c.method === "POST" && c.path === "/live/record")).toBe(false);
  });

  it("starts now without delay nor cadence wait", async () => {
    const { client, calls } = fakeEngine({
      "POST /live/start": () => ({ status: 200, body: COUNTDOWN }),
      "GET /live": () => ({ status: 200, body: COUNTDOWN }),
      "DELETE /live/record": () => ({ status: 200, body: live(IDLE) }),
      "POST /live/record": () => ({
        status: 200,
        body: live({ ...IDLE, state: "recording" }),
      }),
    });
    render(<App client={client} initialPath="/analyses/live" />);
    fireEvent.click(screen.getByRole("button", { name: "Démarrer" }));
    fireEvent.click(await screen.findByRole("button", { name: "Démarrer maintenant" }));
    await waitFor(() => {
      const record = calls.find((c) => c.method === "POST" && c.path === "/live/record");
      expect(record?.body).toMatchObject({ auto_start: false, delay_s: 0 });
    });
  });
});
