import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { vi } from "vitest";

import { EngineProvider } from "../../shared/api/context";
import type { CaptureOut } from "../../shared/api/types";
import { SESSION, fakeEngine } from "../../test/fakeEngine";
import "../../i18n";
import { VideoOverlay } from "./VideoOverlay";

const FIRST = SESSION.captures[0];

function capture(hasPlayback: boolean): CaptureOut {
  if (!FIRST) throw new Error("fixture without capture");
  return { ...FIRST, has_video: true, has_playback: hasPlayback };
}

type Routes = NonNullable<Parameters<typeof fakeEngine>[0]>;

function renderOverlay(c: CaptureOut, routes: Routes = {}) {
  const { client, calls } = fakeEngine({
    [`POST /captures/${c.id}/video-ticket`]: () => ({
      status: 200,
      body: { url: `/captures/${c.id}/video?ticket=t`, expires_in_s: 600 },
    }),
    [`GET /captures/${c.id}/playback`]: () => ({
      status: 200,
      body: { fps: 30, ts: Array.from({ length: 90 }, (_, k) => 79.563 + k / 30) },
    }),
    ...routes,
  });
  const view = render(
    <QueryClientProvider client={new QueryClient()}>
      <EngineProvider client={client}>
        <VideoOverlay capture={c} />
      </EngineProvider>
    </QueryClientProvider>,
  );
  return { calls, view };
}

function findVideo(container: HTMLElement): Promise<HTMLVideoElement> {
  return waitFor(() => {
    const video = container.querySelector("video");
    if (!(video instanceof HTMLVideoElement)) throw new Error("no video yet");
    return video;
  });
}

describe("replay with the skeleton (issue #42)", () => {
  it("plays the copy slowly by default and changes speed", async () => {
    const c = capture(true);
    const { view } = renderOverlay(c);
    const video = await findVideo(view.container);
    expect(video.getAttribute("src")).toContain(`/captures/${c.id}/video?ticket=t`);
    expect(video.playbackRate).toBe(0.5);
    fireEvent.change(screen.getByRole("combobox", { name: /Vitesse/ }), {
      target: { value: "1" },
    });
    await waitFor(() => {
      expect(video.playbackRate).toBe(1);
    });
    expect(screen.queryByTestId("prepare-playback")).not.toBeInTheDocument();
  });

  it("steps one frame of the copy at a time", async () => {
    const { view } = renderOverlay(capture(true));
    const video = await findVideo(view.container);
    let time = 0;
    Object.defineProperty(video, "currentTime", {
      configurable: true,
      get: () => time,
      set: (value: number) => {
        time = value;
      },
    });
    const pause = vi.fn();
    video.pause = pause;
    // The copy's timing must be loaded before frames are counted on it.
    await waitFor(() => {
      time = 0;
      fireEvent.click(screen.getByRole("button", { name: "Image suivante" }));
      expect(time).toBeCloseTo(1.5 / 30);
    });
    fireEvent.click(screen.getByRole("button", { name: "Image suivante" }));
    expect(time).toBeCloseTo(2.5 / 30);
    fireEvent.keyDown(screen.getByTestId("replay-stage"), { key: "ArrowLeft" });
    expect(time).toBeCloseTo(1.5 / 30);
    expect(pause).toHaveBeenCalled();
  });

  it("prepares the copy of an older capture and shows the progress", async () => {
    const c = capture(false);
    const { calls } = renderOverlay(c, {
      [`POST /captures/${c.id}/playback`]: () => ({
        status: 202,
        body: { id: "job-1", status: "queued", progress: 0 },
      }),
      "GET /jobs/job-1": () => ({
        status: 200,
        body: { id: "job-1", status: "running", progress: 0.4 },
      }),
    });
    expect(await screen.findByText(/redresse la vidéo/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Préparer la vidéo" }));
    expect(await screen.findByText("Préparation de la vidéo… 40 %")).toBeInTheDocument();
    expect(calls.some((x) => x.method === "POST" && x.path === `/captures/${c.id}/playback`)).toBe(
      true,
    );
  });

  it("follows the copy the engine makes by itself after an analysis", async () => {
    const c = capture(false);
    const job = { id: "auto", kind: "playback", capture_id: c.id, status: "running", progress: 0.7 };
    renderOverlay(c, {
      "GET /jobs": () => ({ status: 200, body: [job] }),
      "GET /jobs/auto": () => ({ status: 200, body: job }),
    });
    expect(await screen.findByText("Préparation de la vidéo… 70 %")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Préparer la vidéo" })).not.toBeInTheDocument();
  });

  it("says why the preparation failed", async () => {
    const c = capture(false);
    renderOverlay(c, {
      [`POST /captures/${c.id}/playback`]: () => ({
        status: 202,
        body: { id: "job-2", status: "queued", progress: 0 },
      }),
      "GET /jobs/job-2": () => ({
        status: 200,
        body: { id: "job-2", status: "failed", progress: 0, error: "no rider" },
      }),
    });
    fireEvent.click(await screen.findByRole("button", { name: "Préparer la vidéo" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "La vidéo n'a pas pu être préparée : no rider",
    );
  });
});
