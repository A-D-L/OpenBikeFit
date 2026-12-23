// Background jobs of the engine (analyses, playback copies), as the screens follow them.
import type { JobOut } from "./api/types";

/** Nothing more will happen to the job: stop asking for it. */
export function isFinished(status: JobOut["status"] | undefined): boolean {
  return status === "done" || status === "failed" || status === "cancelled";
}
