import { defineConfig } from "vitest/config";

// Served under /v1/camera/ so that the page's protocol version is part of its address (§11).
// GitHub Pages serves the repository under /OpenBikeFit/: the Pages build sets CAMERA_BASE.
export default defineConfig({
  base: process.env.CAMERA_BASE ?? "/v1/camera/",
  build: { target: "es2022" },
  test: { globals: true, environment: "node" },
});
