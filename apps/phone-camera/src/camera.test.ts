import { cameraConstraints, MAX_BITRATE_BPS, sentVideo, TARGET_FPS, tuneSender } from "./camera";

function report(entries: Record<string, unknown>[]): RTCStatsReport {
  return new Map(entries.map((e, i) => [String(i), e])) as unknown as RTCStatsReport;
}

describe("camera settings", () => {
  it("asks for 720p at a high frame rate", () => {
    const video = cameraConstraints().video as MediaTrackConstraints;
    expect(video.width).toEqual({ ideal: 1280 });
    expect(video.height).toEqual({ ideal: 720 });
    expect(video.frameRate).toEqual({ ideal: 60, min: 24 });
  });

  it("keeps the frame rate and lifts the bitrate cap", async () => {
    let applied: (RTCRtpSendParameters & { degradationPreference?: string }) | undefined;
    const sender = {
      track: { contentHint: "" },
      getParameters: () => ({ encodings: [{}], transactionId: "t", codecs: [], headerExtensions: [], rtcp: {} }),
      setParameters: (p: RTCRtpSendParameters) => {
        applied = p;
        return Promise.resolve();
      },
    } as unknown as RTCRtpSender;
    await tuneSender(sender);
    expect(applied?.degradationPreference).toBe("maintain-framerate");
    expect(applied?.encodings[0]).toEqual({ maxBitrate: MAX_BITRATE_BPS, maxFramerate: TARGET_FPS });
  });
});

describe("sent video", () => {
  it("reads size and frame rate from the outbound video stream", () => {
    const stats = report([
      { type: "candidate-pair" },
      { type: "outbound-rtp", kind: "video", frameWidth: 1280, frameHeight: 720, framesPerSecond: 29.7 },
    ]);
    expect(sentVideo(stats)).toEqual({ width: 1280, height: 720, fps: 29.7 });
  });

  it("is unknown before the first frame", () => {
    expect(sentVideo(report([{ type: "outbound-rtp", kind: "video" }]))).toBeNull();
  });
});
