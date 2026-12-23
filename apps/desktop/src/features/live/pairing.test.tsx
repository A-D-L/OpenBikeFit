import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { App } from "../../App";
import type { LiveStatusOut, PairingOut, RecordingOut } from "../../shared/api/types";
import { fakeEngine } from "../../test/fakeEngine";

// No preview socket in these tests: live mode only has to start.
vi.mock("../../shared/api/ws", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../shared/api/ws")>()),
  subscribePreview: () => ({ close: () => undefined }),
}));

const WAITING: PairingOut = {
  state: "waiting",
  url: "https://cam.example/v1/camera/#room=r&key=k",
  expires_at: "2026-12-20T12:05:00Z",
  qr: ["101", "010", "101"],
};

const CONNECTED: PairingOut = { state: "connected", width: 1280, height: 720, fps: 30 };

const RECORDING: RecordingOut = {
  state: "recording",
  auto_start: true,
  duration_s: 30,
  elapsed_s: 4,
  delay_s: 0,
  starts_in_s: null,
  frames: 120,
  cadence_rpm: 88,
  job_id: null,
  error: null,
};

/** The phone left, or the link failed after video had arrived (width known). */
const LOST: PairingOut[] = [
  { state: "closed", error: "phone_disconnected" },
  { state: "failed", error: "connection_failed", width: 1280, height: 720 },
];

function live(running: boolean, recording?: RecordingOut): LiveStatusOut {
  return {
    running,
    source: "phone",
    captured: 0,
    processed: 0,
    dropped: 0,
    errors: 0,
    ...(recording ? { recording } : {}),
  };
}

function pickPhone() {
  fireEvent.change(screen.getByLabelText("Source"), { target: { value: "phone" } });
}

describe("phone pairing", () => {
  it("shows a QR code once pairing starts", async () => {
    const { client, calls } = fakeEngine({
      "GET /pairing": () => ({ status: 200, body: { state: "idle" } }),
      "POST /pairing": () => ({ status: 200, body: WAITING }),
    });
    render(<App client={client} initialPath="/analyses/live" />);
    pickPhone();
    const card = await screen.findByTestId("pairing");
    expect(screen.getByRole("button", { name: "Démarrer" })).toBeDisabled();
    fireEvent.click(within(card).getByRole("button", { name: "Jumeler un téléphone" }));
    const qr = await screen.findByTestId("pairing-qr");
    // Quiet zone of 4 modules around a 3×3 code; 5 dark modules.
    expect(qr.getAttribute("viewBox")).toBe("0 0 11 11");
    expect(qr.querySelector("path")?.getAttribute("d")?.match(/M/g)).toHaveLength(5);
    expect(screen.getByText("En attente du téléphone…")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.path === "/pairing")).toBe(true);
  });

  it("lets live mode start once the phone is connected", async () => {
    const { client, calls } = fakeEngine({
      "GET /pairing": () => ({
        status: 200,
        body: { state: "connected", width: 1920, height: 1080 },
      }),
      "POST /live/start": () => ({
        status: 200,
        body: { running: true, source: "phone", captured: 0, processed: 0, dropped: 0, errors: 0 },
      }),
    });
    render(<App client={client} initialPath="/analyses/live" />);
    pickPhone();
    expect(await screen.findByText(/Téléphone connecté/)).toBeInTheDocument();
    const start = screen.getByRole("button", { name: "Démarrer" });
    expect(start).toBeEnabled();
    fireEvent.click(start);
    await screen.findByRole("button", { name: "Arrêter le direct" });
    expect(calls.find((c) => c.path === "/live/start")?.body).toEqual({
      source: "phone",
      profile_id: "road-endurance",
    });
  });

  it("explains when pairing is not configured", async () => {
    const { client } = fakeEngine({
      "GET /pairing": () => ({ status: 200, body: { state: "idle", error: "unavailable" } }),
    });
    render(<App client={client} initialPath="/analyses/live" />);
    pickPhone();
    expect(await screen.findByText(/n'est pas configuré/)).toBeInTheDocument();
  });

  it("says when no pairing relay can be reached", async () => {
    const { client } = fakeEngine({
      "GET /pairing": () => ({
        status: 200,
        body: { state: "failed", error: "relay_unreachable" },
      }),
    });
    render(<App client={client} initialPath="/analyses/live" />);
    pickPhone();
    expect(await screen.findByRole("alert")).toHaveTextContent("relais de jumelage");
    expect(screen.getByText(/importez la vidéo/)).toBeInTheDocument();
  });

  it("says the video never goes through the Internet", async () => {
    const { client } = fakeEngine();
    render(<App client={client} initialPath="/analyses/live" />);
    pickPhone();
    expect(await screen.findByText(/ne passe jamais par Internet/)).toBeInTheDocument();
  });

  it("shows what the phone sends, and warns when too few frames arrive", async () => {
    const { client } = fakeEngine({
      "GET /pairing": () => ({
        status: 200,
        body: { state: "connected", width: 1280, height: 720, fps: 3.7 },
      }),
    });
    render(<App client={client} initialPath="/analyses/live" />);
    pickPhone();
    expect(await screen.findByTestId("pairing-received")).toHaveTextContent(
      "1280×720 · 4 images/s",
    );
    expect(screen.getByRole("alert")).toHaveTextContent("au moins 20");
  });

  it("does not warn at a good frame rate", async () => {
    const { client } = fakeEngine({
      "GET /pairing": () => ({
        status: 200,
        body: { state: "connected", width: 1280, height: 720, fps: 29.8 },
      }),
    });
    render(<App client={client} initialPath="/analyses/live" />);
    pickPhone();
    expect(await screen.findByTestId("pairing-received")).toHaveTextContent("30 images/s");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  describe("level measured by the phone (issue #46)", () => {
    function levelLine(pairing: PairingOut): Promise<HTMLElement> {
      const { client } = fakeEngine({ "GET /pairing": () => ({ status: 200, body: pairing }) });
      render(<App client={client} initialPath="/analyses/live" />);
      pickPhone();
      return screen.findByTestId("pairing-motion");
    }

    it("shows the tilt in whole degrees, as a measurement", async () => {
      const line = await levelLine({ ...CONNECTED, motion: "ok", roll_deg: -8.3 });
      expect(line).toHaveTextContent("penché de 8°");
      expect(line).toHaveClass("muted");
    });

    it("says level when the tilt rounds to zero", async () => {
      const line = await levelLine({ ...CONNECTED, motion: "ok", roll_deg: 0.2 });
      expect(line).toHaveTextContent("téléphone : droit");
    });

    it("waits for the sensor just after connecting", async () => {
      const line = await levelLine({ ...CONNECTED, motion: "pending" });
      expect(line).toHaveTextContent("en attente du capteur");
    });

    it("warns, without blocking, when no level arrives", async () => {
      const line = await levelLine({ ...CONNECTED, motion: "missing" });
      expect(line).toHaveTextContent("Aucune mesure de niveau");
      expect(line).toHaveClass("tone-warn");
      expect(screen.queryByRole("alert")).toBeNull();
      expect(screen.getByRole("button", { name: "Démarrer" })).toBeEnabled();
    });

    it("says nothing for an engine that does not report it", async () => {
      const { client } = fakeEngine({ "GET /pairing": () => ({ status: 200, body: CONNECTED }) });
      render(<App client={client} initialPath="/analyses/live" />);
      expect(await screen.findByTestId("pairing-received")).toBeInTheDocument();
      expect(screen.queryByTestId("pairing-motion")).toBeNull();
    });
  });

  it("keeps the phone selected when it is already connected", async () => {
    const { client } = fakeEngine({ "GET /pairing": () => ({ status: 200, body: CONNECTED }) });
    render(<App client={client} initialPath="/analyses/live" />);
    expect(await screen.findByText(/Téléphone connecté/)).toBeInTheDocument();
    expect(screen.getByLabelText("Source")).toHaveValue("phone");
    expect(screen.getByRole("button", { name: "Démarrer" })).toBeEnabled();
  });

  it("asks before disconnecting the phone", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const { client, calls } = fakeEngine({
      "GET /pairing": () => ({ status: 200, body: CONNECTED }),
      "DELETE /pairing": () => ({ status: 200, body: { state: "closed" } }),
    });
    render(<App client={client} initialPath="/analyses/live" />);
    const disconnect = await screen.findByRole("button", { name: "Déconnecter le téléphone" });
    fireEvent.click(disconnect);
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    confirm.mockReturnValue(true);
    fireEvent.click(disconnect);
    await waitFor(() => {
      expect(calls.filter((c) => c.method === "DELETE" && c.path === "/pairing")).toHaveLength(1);
    });
    confirm.mockRestore();
  });

  it("does not let the phone be disconnected during a recording", async () => {
    const { client } = fakeEngine({
      "GET /pairing": () => ({ status: 200, body: CONNECTED }),
      "POST /live/start": () => ({ status: 200, body: live(true, RECORDING) }),
      "GET /live": () => ({ status: 200, body: live(true, RECORDING) }),
    });
    render(<App client={client} initialPath="/analyses/live" />);
    await screen.findByText(/Téléphone connecté/);
    fireEvent.click(screen.getByRole("button", { name: "Démarrer" }));
    const disconnect = screen.getByRole("button", { name: "Déconnecter le téléphone" });
    await waitFor(() => {
      expect(disconnect).toBeDisabled();
    });
  });

  it("cancels a pending pairing without asking", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const { client, calls } = fakeEngine({
      "GET /pairing": () => ({ status: 200, body: WAITING }),
      "DELETE /pairing": () => ({ status: 200, body: { state: "closed" } }),
    });
    render(<App client={client} initialPath="/analyses/live" />);
    pickPhone();
    fireEvent.click(await screen.findByRole("button", { name: "Annuler le jumelage" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "DELETE" && c.path === "/pairing")).toBe(true);
    });
    expect(confirm).not.toHaveBeenCalled();
    confirm.mockRestore();
  });

  it.each(LOST)("explains that the phone was lost ($state)", async (lost) => {
    const { client } = fakeEngine({ "GET /pairing": () => ({ status: 200, body: lost }) });
    render(<App client={client} initialPath="/analyses/live" />);
    pickPhone();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "La liaison avec le téléphone s'est arrêtée",
    );
    expect(screen.getByRole("button", { name: "Afficher un nouveau code QR" })).toBeEnabled();
  });

  it("does not call a failed first connection a lost phone", async () => {
    const { client } = fakeEngine({
      "GET /pairing": () => ({ status: 200, body: { state: "failed", error: "connection_failed" } }),
    });
    render(<App client={client} initialPath="/analyses/live" />);
    pickPhone();
    expect(await screen.findByText("La connexion a échoué.")).toBeInTheDocument();
    expect(screen.queryByText(/s'est arrêtée/)).toBeNull();
  });

  it("stops live mode when the phone is lost", { timeout: 10_000 }, async () => {
    let lost = false;
    const { client, calls } = fakeEngine({
      "GET /pairing": () => ({
        status: 200,
        body: lost ? { state: "closed", error: "phone_disconnected" } : CONNECTED,
      }),
      "POST /live/start": () => ({ status: 200, body: live(true) }),
      "POST /live/stop": () => ({ status: 200, body: live(false) }),
    });
    render(<App client={client} initialPath="/analyses/live" />);
    await screen.findByText(/Téléphone connecté/);
    fireEvent.click(screen.getByRole("button", { name: "Démarrer" }));
    await screen.findByRole("button", { name: "Arrêter le direct" });
    lost = true; // noticed at the next poll (CONNECTED_POLL_MS)
    expect(
      await screen.findByText(/liaison avec le téléphone s'est arrêtée/, {}, { timeout: 5000 }),
    ).toBeInTheDocument();
    await screen.findByRole("button", { name: "Démarrer" });
    expect(calls.some((c) => c.method === "POST" && c.path === "/live/stop")).toBe(true);
  });

  it("says clearly when the phone is gone at start", async () => {
    const { client } = fakeEngine({
      "GET /pairing": () => ({ status: 200, body: CONNECTED }),
      "POST /live/start": () => ({
        status: 409,
        body: {
          title: "PhoneNotConnectedError",
          status: 409,
          code: "phone_not_connected",
          detail: "no phone is connected",
        },
      }),
    });
    render(<App client={client} initialPath="/analyses/live" />);
    await screen.findByText(/Téléphone connecté/);
    fireEvent.click(screen.getByRole("button", { name: "Démarrer" }));
    expect(await screen.findByText(/Le téléphone n'est plus connecté/)).toBeInTheDocument();
    expect(screen.queryByText(/no phone is connected/)).toBeNull();
  });
});
