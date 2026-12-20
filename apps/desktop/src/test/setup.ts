import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

import "../i18n";

afterEach(() => {
  cleanup();
});

// jsdom has no object URLs; images built from blobs only need a placeholder address.
if (typeof URL.createObjectURL !== "function") {
  let next = 0;
  URL.createObjectURL = () => `blob:test/${String(next++)}`;
  URL.revokeObjectURL = () => undefined;
}
