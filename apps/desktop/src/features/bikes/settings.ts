// Pure helpers for bike settings (kept out of components: testable).

/** Parse the settings form: empty fields are left out, French decimals accepted. */
export function parseSettings(
  form: Record<string, string>,
): { settings: Record<string, number>; invalid: string[] } {
  const settings: Record<string, number> = {};
  const invalid: string[] = [];
  for (const [key, text] of Object.entries(form)) {
    const trimmed = text.trim();
    if (trimmed === "") continue;
    const value = Number(trimmed.replace(",", "."));
    if (Number.isFinite(value)) settings[key] = value;
    else invalid.push(key);
  }
  return { settings, invalid };
}

/** Form values from stored settings (so a new revision starts from the previous one). */
export function settingsToForm(settings: Record<string, number> | undefined): Record<string, string> {
  const form: Record<string, string> = {};
  for (const [key, value] of Object.entries(settings ?? {})) form[key] = String(value);
  return form;
}

/** "+6" / "-4" / "0": a signed change for display. */
export function signed(value: number, digits = 0): string {
  const rounded = value.toFixed(digits);
  return value > 0 ? `+${rounded}` : rounded;
}
