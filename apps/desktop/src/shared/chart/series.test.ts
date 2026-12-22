import { linePath, makeScale, strokeWindow, ticks, type Box } from "./series";

const BOX: Box = { width: 140, height: 120, left: 40, top: 10, bottom: 10 };

describe("series chart helpers", () => {
  it("scales time to x and values to y, covering the band", () => {
    const scale = makeScale([0, 1, 2], [32, 50, 41], [30, 45], BOX);
    expect([scale.yMin, scale.yMax]).toEqual([30, 50]);
    expect(scale.x(0)).toBe(40);
    expect(scale.x(2)).toBe(140);
    expect(scale.y(50)).toBe(10);
    expect(scale.y(30)).toBe(110);
  });

  it("breaks the line at gaps", () => {
    const scale = makeScale([0, 1, 2, 3], [40, null, 40, 40], null, BOX);
    const path = linePath([0, 1, 2, 3], [40, null, 40, 40], scale);
    expect(path.match(/M/g)).toHaveLength(2);
    expect(path.match(/L/g)).toHaveLength(1);
  });

  it("labels the axis from top to bottom", () => {
    const scale = makeScale([0, 1], [70, 150], null, BOX);
    expect(ticks(scale)).toEqual([150, 110, 70]);
  });

  it("keeps a readable window of strokes", () => {
    const bdc = [10, 30, 50, 70, 90];
    expect(strokeWindow(100, bdc, 2)).toEqual([0, 51]);
    expect(strokeWindow(100, bdc, 10)).toEqual([0, 100]);
    expect(strokeWindow(100, [], 3)).toEqual([0, 100]);
  });
});
