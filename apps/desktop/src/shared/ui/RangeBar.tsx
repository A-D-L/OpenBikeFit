import { barBounds } from "../../features/session/advice";
import { percentOn } from "../format";

/** A value against its target range (the band); purely visual, the text says the same. */
export function RangeBar({
  low,
  high,
  value,
}: {
  low: number;
  high: number;
  value: number | null;
}) {
  const [min, max] = barBounds(low, high, value);
  return (
    <div className="range-bar" aria-hidden="true">
      <div
        className="target"
        style={{
          left: `${String(percentOn(low, min, max))}%`,
          right: `${String(100 - percentOn(high, min, max))}%`,
        }}
      />
      {value != null && (
        <div className="value" style={{ left: `${String(percentOn(value, min, max))}%` }} />
      )}
    </div>
  );
}
