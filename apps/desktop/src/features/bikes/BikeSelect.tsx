import { useTranslation } from "react-i18next";

import type { BikeOut } from "../../shared/api/types";

/** The bike an analysis belongs to; "" means no bike. Shared by analyse, live and report. */
export function BikeSelect({
  bikes,
  value,
  onChange,
  disabled = false,
}: {
  bikes: BikeOut[];
  value: string;
  onChange: (bikeId: string) => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <select
      value={value}
      disabled={disabled}
      onChange={(e) => {
        onChange(e.target.value);
      }}
    >
      <option value="">{t("analysis.noBike")}</option>
      {bikes.map((b) => (
        <option key={b.id} value={b.id}>
          {b.name}
        </option>
      ))}
    </select>
  );
}
