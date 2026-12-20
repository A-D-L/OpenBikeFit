// First launch: shown once, until the rider starts (or has data already).
const KEY = "obf.welcomed";

export function welcomed(): boolean {
  try {
    return window.localStorage.getItem(KEY) === "1";
  } catch {
    return false; // storage refused: show the welcome screen, it is harmless
  }
}

export function markWelcomed(): void {
  try {
    window.localStorage.setItem(KEY, "1");
  } catch {
    // Nothing to do: the screen will simply show again next time.
  }
}
