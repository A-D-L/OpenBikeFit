import { formatSetting } from "./format";

describe("formatSetting", () => {
  it("shows the unit and French decimals", () => {
    expect(formatSetting(726, "mm")).toBe("726 mm");
    expect(formatSetting(172.5, "mm")).toBe("172,5 mm");
    expect(formatSetting(-6, "deg")).toBe("-6°");
    expect(formatSetting(3, undefined)).toBe("3");
  });
});
