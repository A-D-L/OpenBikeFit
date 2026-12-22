import { formatProviders, formatSetting, formatStamp } from "./format";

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

describe("formatStamp", () => {
  it("gives the local date and time, zero-padded", () => {
    expect(formatStamp(new Date(2026, 11, 21, 14, 5).toISOString())).toBe("2026-12-21 14:05");
    expect(formatStamp(new Date(2027, 0, 2, 7, 9).toISOString())).toBe("2027-01-02 07:09");
  });
});
