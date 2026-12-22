import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useEngine } from "../../shared/api/context";
import type { ComparisonOut } from "../../shared/api/types";
import { signed } from "../../shared/format";
import { DifferenceList } from "../../shared/ui/DifferenceList";

/** Units of the bike settings, by key ("mm", "deg"). */
export function useSettingUnits(): Record<string, string> {
  const engine = useEngine();
  const keys = useQuery({ queryKey: ["bike-settings"], queryFn: engine.bikeSettings });
  return Object.fromEntries((keys.data ?? []).map((k) => [k.key, k.unit]));
}

/** Before / after: the settings noted as changed, then how the measurements moved. */
export function ComparisonView({ comparison }: { comparison: ComparisonOut }) {
  const { t } = useTranslation();
  const units = useSettingUnits();
  const changed = Object.entries(comparison.adjustment);
  return (
    <div className="stack">
      <div>
        <strong>{t("analysis.changed")} : </strong>
        {changed.length === 0 ? (
          <span className="muted">{t("analysis.unchanged")}</span>
        ) : (
          changed.map(([k, v]) => (
            <span key={k} className="badge warn" style={{ marginRight: 8 }}>
              {t(`settingKeys.${k}`)} {signed(v, 1)} {t(`units.${units[k] ?? "mm"}`)}
            </span>
          ))
        )}
      </div>
      {comparison.changes.length > 0 && (
        <div>
          <strong>{t("analysis.effects")}</strong>
          <p className="muted">{t("analysis.effectsHelp")}</p>
          <DifferenceList differences={comparison.changes} kind="change" />
        </div>
      )}
    </div>
  );
}
