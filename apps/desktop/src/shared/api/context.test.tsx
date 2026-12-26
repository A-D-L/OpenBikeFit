import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";

import { App } from "../../App";

const invoke = vi.hoisted(() => vi.fn<(command: string) => Promise<unknown>>());
vi.mock("@tauri-apps/api/core", () => ({ invoke }));

describe("an engine that dies", () => {
  let alive = true;

  beforeEach(() => {
    alive = true;
    Object.assign(window, { __TAURI_INTERNALS__: {} });
    vi.stubGlobal("fetch", () => Promise.resolve(new Response("[]", { status: 200 })));
    invoke.mockImplementation((command) => {
      if (command === "engine_restart") alive = true;
      else if (!alive) return Promise.reject(new Error("stopped"));
      return Promise.resolve({ port: 4242, secret: "s" });
    });
  });

  afterEach(() => {
    Reflect.deleteProperty(window, "__TAURI_INTERNALS__");
    vi.unstubAllGlobals();
  });

  it("is reported, and started again on request", async () => {
    render(<App initialPath="/bikes" />);
    expect(await screen.findByRole("heading", { name: "Vélos" })).toBeInTheDocument();
    alive = false;
    const notice = await screen.findByTestId("engine-stopped", {}, { timeout: 4000 });
    expect(notice).toHaveTextContent("Vos analyses déjà faites sont intactes");
    fireEvent.click(screen.getByRole("button", { name: "Redémarrer le moteur" }));
    expect(await screen.findByRole("heading", { name: "Vélos" })).toBeInTheDocument();
    expect(invoke).toHaveBeenCalledWith("engine_restart");
  });
});
