import { useTranslation } from "react-i18next";

import type { DifferenceOut } from "../api/types";
import { formatNumber, signed } from "../format";
import { Badge } from "./Badge";

/** Before/after or left/right differences, with whether each one is beyond measurement noise. */
export function DifferenceList({
  differences,
  kind,
}: {
  differences: DifferenceOut[];
  kind: "change" | "asymmetry";
}) {
  const { t } = useTranslation();
  const unit = (d: DifferenceOut) => t(`unitAfter.${d.unit}`);
  return (
    <ul className="plain differences">
      {differences.map((d) => (
        <li key={d.metric} className="row" style={{ justifyContent: "space-between" }}>
          <span>
            {t(`metric.${d.metric}`)}
            <br />
            <span className="muted">
              {kind === "asymmetry"
                ? t("asymmetry.row", {
                    before: formatNumber(d.before),
                    after: formatNumber(d.after),
                    change: signed(d.change ?? 0),
                    threshold: formatNumber(d.threshold),
                    unit: unit(d),
                  })
                : t("analysis.change", {
                    before: formatNumber(d.before),
                    after: formatNumber(d.after),
                    change: signed(d.change ?? 0),
                    unit: unit(d),
                  })}
            </span>
          </span>
          <Badge
            tone={d.notable ? "warn" : "ok"}
            label={d.notable ? t("asymmetry.notable") : t("asymmetry.noise")}
          />
        </li>
      ))}
    </ul>
  );
}
