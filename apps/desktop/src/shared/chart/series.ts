// Pure helpers to draw a time series as an SVG path (no chart library: one series, one band).

export interface Box {
  width: number;
  height: number;
  left: number; // room for the axis labels
  top: number;
  bottom: number;
}

export interface Scale {
  x: (t: number) => number;
  y: (v: number) => number;
  yMin: number;
  yMax: number;
}

/** Linear scales; the y range covers the data and the band, rounded out to `step`. */
export function makeScale(
  ts: number[],
  values: (number | null)[],
  band: [number, number] | null,
  box: Box,
  step = 10,
): Scale {
  const finite = values.filter((v): v is number => v !== null && Number.isFinite(v));
  const lows = [...finite, ...(band ? [band[0]] : [])];
  const highs = [...finite, ...(band ? [band[1]] : [])];
  const yMin = lows.length ? Math.floor(Math.min(...lows) / step) * step : 0;
  const yMax = highs.length ? Math.ceil(Math.max(...highs) / step) * step : step;
  const t0 = ts[0] ?? 0;
  const t1 = ts.at(-1) ?? 1;
  const plotW = box.width - box.left;
  const plotH = box.height - box.top - box.bottom;
  return {
    x: (t) => box.left + (t1 > t0 ? ((t - t0) / (t1 - t0)) * plotW : 0),
    y: (v) => box.top + (yMax > yMin ? ((yMax - v) / (yMax - yMin)) * plotH : plotH / 2),
    yMin,
    yMax,
  };
}

/** SVG path of the series; a gap (null) starts a new segment instead of drawing across it. */
export function linePath(ts: number[], values: (number | null)[], scale: Scale): string {
  let path = "";
  let pen = false;
  values.forEach((v, i) => {
    const t = ts[i];
    if (v === null || t === undefined || !Number.isFinite(v)) {
      pen = false;
      return;
    }
    path += `${pen ? "L" : "M"}${scale.x(t).toFixed(1)} ${scale.y(v).toFixed(1)}`;
    pen = true;
  });
  return path;
}

/**
 * Frames ``[start, end)`` covering the first ``strokes`` pedal strokes (from just before the
 * first detected bottom dead centre); everything when there are fewer.
 */
export function strokeWindow(length: number, bdc: number[], strokes: number): [number, number] {
  const first = bdc[0];
  const last = bdc[strokes];
  if (first === undefined || last === undefined) return [0, length];
  const lead = Math.round(((bdc[1] ?? first) - first) / 2);
  return [Math.max(0, first - lead), Math.min(length, last + 1)];
}

/** Evenly spaced tick values between the scale's bounds (both included). */
export function ticks(scale: Scale, count = 3): number[] {
  if (count < 2) return [scale.yMin];
  const step = (scale.yMax - scale.yMin) / (count - 1);
  return Array.from({ length: count }, (_, i) => Math.round(scale.yMax - i * step));
}
