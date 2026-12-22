import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { useEngine } from "../../shared/api/context";
import type { CaptureOut } from "../../shared/api/types";
import { drawSkeleton, fitContain, nearestIndex } from "../../shared/overlay/skeleton";

/** The capture's video with its keypoint track drawn over it, frame-synchronised. */
export function VideoOverlay({ capture }: { capture: CaptureOut }) {
  const engine = useEngine();
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const trackId = capture.track_id;

  const track = useQuery({
    queryKey: ["track", trackId],
    queryFn: () => engine.track(trackId ?? ""),
    enabled: trackId !== null,
    staleTime: Number.POSITIVE_INFINITY, // tracks are immutable
  });
  const videoUrl = useQuery({
    queryKey: ["video-url", capture.id],
    queryFn: () => engine.videoUrl(capture.id),
    enabled: capture.has_video,
    staleTime: 5 * 60 * 1000, // tickets last 10 min
  });

  useEffect(() => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    const data = track.data;
    if (!video || !canvas || !data) return;
    let frame = 0;
    const side = capture.analysis?.side ?? null;
    const draw = () => {
      const ctx = canvas.getContext("2d");
      const rect = canvas.getBoundingClientRect();
      if (ctx && rect.width > 0) {
        const dpr = window.devicePixelRatio || 1;
        canvas.width = Math.round(rect.width * dpr);
        canvas.height = Math.round(rect.height * dpr);
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, rect.width, rect.height);
        const index = nearestIndex(data.ts, video.currentTime);
        const points = data.points[index];
        if (points) {
          const fit = fitContain(capture.camera.width, capture.camera.height, rect.width, rect.height);
          drawSkeleton(ctx, points, fit, side);
        }
      }
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(frame);
    };
  }, [track.data, capture]);

  return (
    <div className="stage">
      {videoUrl.data && <video ref={videoRef} src={videoUrl.data} controls muted playsInline />}
      <canvas ref={canvasRef} style={{ pointerEvents: "none" }} />
    </div>
  );
}
