import { defineConfig } from "vitest/config";

// Served under /v1/camera/ so that the page's protocol version is part of its address (§11).
export default defineConfig({
  base: "/v1/camera/",
  build: { target: "es2022" },
  test: { globals: true, environment: "node" },
});
