import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { EngineProvider } from "../../shared/api/context";
import { fakeEngine } from "../../test/fakeEngine";
import "../../i18n";
import { CalibrationPanel, toSourcePoint } from "./CalibrationPanel";

describe("toSourcePoint", () => {
  const box = { left: 10, top: 20, width: 800, height: 600 };

  it("maps clicks through the letterbox to source pixels", () => {
    // 1600×800 source in an 800×600 box: scale 0.5, 100 px bands above and below.
    expect(toSourcePoint(10, 120, box, 1600, 800)).toEqual([0, 0]);
    expect(toSourcePoint(810, 520, box, 1600, 800)).toEqual([1600, 800]);
    expect(toSourcePoint(410, 320, box, 1600, 800)).toEqual([800, 400]);
  });

  it("ignores clicks in the bands", () => {
    expect(toSourcePoint(400, 50, box, 1600, 800)).toBeNull();
  });
});

describe("CalibrationPanel", () => {
  it("turns two clicks and a known length into a scale", async () => {
    const jpeg = new Blob([new Uint8Array([0xff, 0xd8])], { type: "image/jpeg" });
    const { client, calls } = fakeEngine({
      "POST /calibration/scale": () => ({
        status: 200,
        body: { mm_per_px: 0.5, length_px: 345 },
      }),
    });
    vi.spyOn(client, "videoFrame").mockResolvedValue({
      blob: jpeg,
      width: 1600,
      height: 1200,
      timeS: 0,
      durationS: 8,
    });
    const applied: number[] = [];
    render(
      <QueryClientProvider client={new QueryClient()}>
        <EngineProvider client={client}>
          <CalibrationPanel
            source={{ kind: "file", path: "C:/v.mp4" }}
            onApply={(v) => applied.push(v)}
            onClose={() => undefined}
          />
        </EngineProvider>
      </QueryClientProvider>,
    );
    const stage = await screen.findByTestId("calibration-stage");
    await screen.findByText(/Image à/); // the frame is loaded
    stage.getBoundingClientRect = () =>
      ({ left: 0, top: 0, width: 800, height: 600 }) as DOMRect;
    fireEvent.click(stage, { clientX: 100, clientY: 100 });
    fireEvent.click(stage, { clientX: 100, clientY: 272.5 });
    expect(await screen.findByTestId("calibration-result")).toHaveTextContent("0,500 mm par pixel");
    const request = calls.find((c) => c.path === "/calibration/scale");
    expect(request?.body).toEqual({ a: [200, 200], b: [200, 545], length_mm: 172.5 });
    fireEvent.click(screen.getByRole("button", { name: "Utiliser cette échelle" }));
    await waitFor(() => {
      expect(applied).toEqual([0.5]);
    });
  });
});
