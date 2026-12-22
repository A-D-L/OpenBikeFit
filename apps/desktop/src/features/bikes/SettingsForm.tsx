import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { SettingOut } from "../../shared/api/types";
import { parseSettings, settingsToForm } from "./settings";

/** Edit the bike settings of an analysis, starting from the recorded ones. */
export function SettingsForm({
  keys,
  initial,
  onSave,
  onCancel,
}: {
  keys: SettingOut[];
  initial: Record<string, number>;
  onSave: (settings: Record<string, number>) => Promise<unknown>;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [form, setForm] = useState<Record<string, string>>(() => settingsToForm(initial));
  const { settings, invalid } = parseSettings(form);
  const save = useMutation({ mutationFn: () => onSave(settings) });
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <div className="grid">
        {keys.map((k) => (
          <label key={k.key}>
            {t(`settingKeys.${k.key}`)} ({t(`units.${k.unit}`)})
            <input
              inputMode="decimal"
              value={form[k.key] ?? ""}
              aria-invalid={invalid.includes(k.key)}
              onChange={(e) => {
                setForm((f) => ({ ...f, [k.key]: e.target.value }));
              }}
            />
          </label>
        ))}
      </div>
      {save.error && (
        <p className="error" role="alert">
          {t("common.error", { message: save.error.message })}
        </p>
      )}
      <div className="row">
        <button className="primary" type="submit" disabled={invalid.length > 0 || save.isPending}>
          {t("common.save")}
        </button>
        <button type="button" onClick={onCancel}>
          {t("common.cancel")}
        </button>
      </div>
    </form>
  );
}
