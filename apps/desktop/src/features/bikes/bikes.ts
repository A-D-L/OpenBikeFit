// Pure helpers for the bike chosen before an analysis (kept out of components: testable).
import type { BikeOut, SessionListItem } from "../../shared/api/types";

/**
 * The bike to preselect: the requested one, else the bike of the newest analysis that has one,
 * else the only bike; "" (no bike) otherwise. Bikes that no longer exist are never chosen.
 */
export function defaultBikeId(
  bikes: BikeOut[],
  sessions: SessionListItem[],
  requested: string | null,
): string {
  const exists = (id: string | undefined): id is string =>
    id !== undefined && bikes.some((b) => b.id === id);
  if (requested !== null && exists(requested)) return requested;
  const latest = sessions.find((s) => s.bike !== null)?.bike?.id; // sessions: newest first
  if (exists(latest)) return latest;
  const [only] = bikes;
  return bikes.length === 1 && only ? only.id : "";
}
