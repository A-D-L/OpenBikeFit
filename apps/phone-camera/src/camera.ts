// Camera capture and WebRTC sender settings for fitting (ARCHITECTURE.md §12).

export const TARGET_WIDTH = 1920;
export const TARGET_HEIGHT = 1080;
export const TARGET_FPS = 60;
export const MIN_FPS = 30;

/** Rear camera, high resolution and frame rate: the knee at BDC moves fast. */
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

/** Keep detail: under congestion, drop frames rather than resolution. */
export async function tuneSender(sender: RTCRtpSender): Promise<void> {
  const track = sender.track;
  if (track) track.contentHint = "detail";
  const params = sender.getParameters();
  params.degradationPreference = "maintain-resolution";
  await sender.setParameters(params);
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

declare global {
  interface RTCRtpSendParameters {
    degradationPreference?: "maintain-framerate" | "maintain-resolution" | "balanced";
  }
}
