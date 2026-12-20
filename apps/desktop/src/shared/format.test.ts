import { formatProviders, formatSetting } from "./format";

describe("formatProviders", () => {
  it("names accelerators and hides the irrelevant ones", () => {
    expect(formatProviders(["AzureExecutionProvider", "CPUExecutionProvider"])).toBe("CPU");
    expect(formatProviders(["CUDAExecutionProvider", "CPUExecutionProvider"])).toBe(
      "GPU NVIDIA (CUDA), CPU",
    );
    expect(formatProviders([])).toBe("CPU");
  });
});

describe("formatSetting", () => {
  it("shows the unit and French decimals", () => {
    expect(formatSetting(726, "mm")).toBe("726 mm");
    expect(formatSetting(172.5, "mm")).toBe("172,5 mm");
    expect(formatSetting(-6, "deg")).toBe("-6°");
    expect(formatSetting(3, undefined)).toBe("3");
  });
});
