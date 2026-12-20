import { fireEvent, render, screen, within } from "@testing-library/react";

import { App } from "../../App";
import type { PairingOut } from "../../shared/api/types";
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

function pickPhone() {
  fireEvent.change(screen.getByLabelText("Source"), { target: { value: "phone" } });
}

describe("phone pairing", () => {
  it("shows a QR code once pairing starts", async () => {
    const { client, calls } = fakeEngine({
      "GET /pairing": () => ({ status: 200, body: { state: "idle" } }),
      "POST /pairing": () => ({ status: 200, body: WAITING }),
    });
    render(<App client={client} initialPath="/live" />);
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
    render(<App client={client} initialPath="/live" />);
    pickPhone();
    expect(await screen.findByText(/Téléphone connecté/)).toBeInTheDocument();
    const start = screen.getByRole("button", { name: "Démarrer" });
    expect(start).toBeEnabled();
    fireEvent.click(start);
    await screen.findByRole("button", { name: "Arrêter" });
    expect(calls.find((c) => c.path === "/live/start")?.body).toEqual({
      source: "phone",
      profile_id: "road-endurance",
    });
  });

  it("explains when pairing is not configured", async () => {
    const { client } = fakeEngine({
      "GET /pairing": () => ({ status: 200, body: { state: "idle", error: "unavailable" } }),
    });
    render(<App client={client} initialPath="/live" />);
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
    render(<App client={client} initialPath="/live" />);
    pickPhone();
    expect(await screen.findByRole("alert")).toHaveTextContent("relais de jumelage");
    expect(screen.getByText(/importez la vidéo/)).toBeInTheDocument();
  });

  it("says the video never goes through the Internet", async () => {
    const { client } = fakeEngine();
    render(<App client={client} initialPath="/live" />);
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
    render(<App client={client} initialPath="/live" />);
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
    render(<App client={client} initialPath="/live" />);
    pickPhone();
    expect(await screen.findByTestId("pairing-received")).toHaveTextContent("30 images/s");
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
