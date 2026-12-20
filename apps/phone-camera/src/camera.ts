// Camera capture and WebRTC sender settings for fitting (ARCHITECTURE.md §12).

// 720p is plenty for the pose model (it works on a 256×192 crop of the rider); frames per
// second are what matter: the knee at the bottom of the stroke moves fast. A 1080p stream
// fell to 3-4 frames/s in a real test (2026-12-20).
export const TARGET_WIDTH = 1280;
export const TARGET_HEIGHT = 720;
export const TARGET_FPS = 60;
export const MIN_FPS = 24;
export const MAX_BITRATE_BPS = 6_000_000; // local network: no reason to starve the encoder

/** Rear camera, 720p, high frame rate. */
export function cameraConstraints(): MediaStreamConstraints {
  return {
    audio: false,
    video: {
      facingMode: { ideal: "environment" },
      width: { ideal: TARGET_WIDTH },
      height: { ideal: TARGET_HEIGHT },
      frameRate: { ideal: TARGET_FPS, min: MIN_FPS },
    },
  };
}

/** Under congestion, lower the resolution rather than the frame rate. */
export async function tuneSender(sender: RTCRtpSender): Promise<void> {
  const track = sender.track;
  if (track) track.contentHint = "motion";
  // Not in every DOM typing yet: set it through a widened type.
  const params: RTCRtpSendParameters & { degradationPreference?: string } =
    sender.getParameters();
  params.degradationPreference = "maintain-framerate";
  for (const encoding of params.encodings) {
    encoding.maxBitrate = MAX_BITRATE_BPS;
    encoding.maxFramerate = TARGET_FPS;
  }
  await sender.setParameters(params);
}

export interface SentVideo {
  width: number;
  height: number;
  fps: number;
}

/** Size and frame rate actually sent, from the sender's statistics. */
export function sentVideo(report: RTCStatsReport): SentVideo | null {
  for (const stats of report.values() as IterableIterator<Record<string, unknown>>) {
    if (stats.type === "outbound-rtp" && stats.kind === "video") {
      const { frameWidth, frameHeight, framesPerSecond } = stats;
      if (typeof frameWidth === "number" && typeof frameHeight === "number") {
        const fps = typeof framesPerSecond === "number" ? framesPerSecond : 0;
        return { width: frameWidth, height: frameHeight, fps };
      }
    }
  }
  return null;
}

export interface WakeLockHandle {
  release(): Promise<void>;
}

/** Keep the screen on (iOS stops the camera when the screen locks). */
export async function keepAwake(nav: Navigator = navigator): Promise<WakeLockHandle | null> {
  if (!("wakeLock" in nav)) return null;
  try {
    return await nav.wakeLock.request("screen");
  } catch {
    return null; // refused (low battery, background tab): the page warns instead
  }
}
