// Formatting helpers: numbers with their unit, French locale.

const LOCALE = "fr-CA";

export function formatNumber(value: number | null | undefined, digits = 0): string {
  if (value == null || !Number.isFinite(value)) return "–";
  return value.toLocaleString(LOCALE, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

/** A bike setting with its unit: "726 mm", "172,5 mm", "-6°". */
export function formatSetting(value: number, unit: string | undefined): string {
  const digits = Number.isInteger(value) ? 0 : 1;
  const number = formatNumber(value, digits);
  if (unit === "deg") return `${number}°`;
  return unit ? `${number} ${unit}` : number;
}

/** Readable accelerator names, from ONNX Runtime execution providers (unknown ones skipped). */
const PROVIDERS: Record<string, string> = {
  CUDAExecutionProvider: "GPU NVIDIA (CUDA)",
  TensorrtExecutionProvider: "GPU NVIDIA (TensorRT)",
  DmlExecutionProvider: "GPU (DirectML)",
  OpenVINOExecutionProvider: "Intel (OpenVINO)",
  CoreMLExecutionProvider: "Apple (Core ML)",
  CPUExecutionProvider: "CPU",
};

export function formatProviders(providers: string[]): string {
  const names = providers.map((p) => PROVIDERS[p]).filter((n): n is string => n !== undefined);
  return names.length ? names.join(", ") : "CPU";
}

const pad = (n: number) => String(n).padStart(2, "0");

/** "2026-12-21 14:05" in local time: the default title of an analysis. */
export function formatStamp(iso: string): string {
  const d = new Date(iso);
  const date = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  return `${date} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleString(LOCALE, { dateStyle: "long", timeStyle: "short" });
}

const UNITS = ["o", "ko", "Mo", "Go", "To"];

export function formatBytes(bytes: number): string {
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < UNITS.length - 1) {
    value /= 1024;
    unit++;
  }
  return `${formatNumber(value, unit === 0 ? 0 : 1)} ${UNITS[unit] ?? "o"}`;
}

/** Where a value sits on a bar spanning `[min, max]`, as a percentage clamped to 0-100. */
export function percentOn(value: number, min: number, max: number): number {
  if (max <= min) return 0;
  return Math.min(100, Math.max(0, ((value - min) / (max - min)) * 100));
}

/** Bounds of the bar that shows a value against its target range, with some margin. */
export function barBounds(low: number, high: number, value: number | null): [number, number] {
  const margin = Math.max(5, (high - low) * 0.75);
  const min = Math.min(low - margin, value ?? low);
  const max = Math.max(high + margin, value ?? high);
  return [Math.floor(min), Math.ceil(max)];
}

/** "+6" / "-4" / "0": a signed change for display. */
export function signed(value: number, digits = 0): string {
  const rounded = value.toFixed(digits);
  return value > 0 ? `+${rounded}` : rounded;
}
