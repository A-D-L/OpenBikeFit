/** Status colour; always shown with its icon and a label (CHARTE.md: never colour alone). */
export type Tone = "ok" | "warn" | "bad";

const ICON: Record<Tone, string> = { ok: "✓", warn: "▲", bad: "⊘" };

export function Badge({ tone, label }: { tone: Tone; label: string }) {
  return (
    <span className={`badge ${tone}`}>
      <span aria-hidden="true">{ICON[tone]}</span>
      {label}
    </span>
  );
}
