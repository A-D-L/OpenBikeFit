// Link and camera states shown on the phone (issue #44): pure, so they can be tested.
import type { WakeLockHandle } from "./camera";

export type LinkMessage = "live" | "interrupted" | "lost" | "failed";
export type CameraProblem = "busy" | "denied" | "other";

/**
 * What to tell the rider for a connection state. "disconnected" is temporary: the browser may
 * recover it, so the camera and the wake lock are kept. When the computer hangs up, browsers
 * report "disconnected" then "failed", not "closed": a lost link gets one neutral text.
 */
export function linkMessage(
  state: RTCPeerConnectionState,
  wasConnected: boolean,
): LinkMessage | null {
  switch (state) {
    case "connected":
      return "live";
    case "disconnected":
      return "interrupted";
    case "failed":
      return wasConnected ? "lost" : "failed";
    case "closed":
      return "lost";
    default:
      return null;
  }
}

const BUSY = new Set(["NotReadableError", "AbortError", "TrackStartError"]);
const DENIED = new Set(["NotAllowedError", "SecurityError", "PermissionDeniedError"]);

/** Name of an error (DOMException or Error), if it has one. */
export function errorName(e: unknown): string | null {
  return typeof e === "object" && e !== null && "name" in e && typeof e.name === "string"
    ? e.name
    : null;
}

/** Why getUserMedia failed: a camera held elsewhere is not a refused permission. */
export function cameraError(e: unknown): CameraProblem {
  const name = errorName(e);
  if (name !== null && BUSY.has(name)) return "busy";
  if (name !== null && DENIED.has(name)) return "denied";
  return "other";
}

interface Tracks {
  getTracks(): { stop(): void }[];
}

/** Free the camera and the screen once the link is over, so that a new scan finds them free. */
export function cameraReleaser(stream: Tracks, wakeLock: WakeLockHandle | null): () => void {
  let released = false;
  return () => {
    if (released) return;
    released = true;
    for (const track of stream.getTracks()) track.stop();
    void wakeLock?.release();
  };
}
