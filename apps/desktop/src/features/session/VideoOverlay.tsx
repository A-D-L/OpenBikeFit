import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";

import { useEngine } from "../../shared/api/context";
import type { CaptureOut } from "../../shared/api/types";
import {
  drawSkeleton,
  fitContain,
  frameAt,
  frameTime,
  nearestIndex,
  playbackRow,
} from "../../shared/overlay/skeleton";
import { DEFAULT_SPEED, SPEEDS, usePreparePlayback } from "./playback";

/**
 * The capture's video with its keypoint track drawn over it, frame-synchronised (issue #42).
 *
 * Captures analysed since #42 play their playback copy: upright like the keypoints, frame k
 * taken at `playback.ts[k]`. Older ones play the stored video as it was kept (when the webview
 * can) until their copy is prepared.
 */
export function VideoOverlay({ capture }: { capture: CaptureOut }) {
  const { t } = useTranslation();
  const engine = useEngine();
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const trackId = capture.track_id;
  const [speed, setSpeed] = useState(DEFAULT_SPEED);
  const [showSkeleton, setShowSkeleton] = useState(true);
  const [unplayable, setUnplayable] = useState(false);
  const prepare = usePreparePlayback(capture.id);

  const track = useQuery({
    queryKey: ["track", trackId],
    queryFn: () => engine.track(trackId ?? ""),
    enabled: trackId !== null,
    staleTime: Number.POSITIVE_INFINITY, // tracks are immutable
  });
  const playback = useQuery({
    queryKey: ["playback", capture.id],
    queryFn: () => engine.playback(capture.id),
    enabled: capture.has_playback,
    staleTime: Number.POSITIVE_INFINITY, // a copy never changes
  });
  const videoUrl = useQuery({
    // The same address serves the copy once it exists: a new ticket then loads it.
    queryKey: ["video-url", capture.id, capture.has_playback],
    queryFn: () => engine.videoUrl(capture.id),
    enabled: capture.has_video,
    staleTime: 5 * 60 * 1000, // tickets last 10 min
  });
  const copy = capture.has_playback ? (playback.data ?? null) : null;
  const fps = copy?.fps ?? capture.camera.fps;

  useEffect(() => {
    setUnplayable(false);
  }, [videoUrl.data]);

  useEffect(() => {
    const video = videoRef.current;
    if (video) {
      video.defaultPlaybackRate = speed;
      video.playbackRate = speed;
    }
  }, [speed, videoUrl.data]);

  useEffect(() => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    const data = track.data;
    if (!video || !canvas || !data) return;
    let frame = 0;
    const side = capture.analysis?.side ?? null;
    /** Track row of the frame on screen, or -1 to draw nothing. */
    const rowOf = (time: number): number => {
      if (!showSkeleton) return -1;
      if (copy) return playbackRow(data.ts, copy.ts, time, copy.fps);
      return capture.has_playback ? -1 : nearestIndex(data.ts, time); // copy timing loading
    };
    const draw = () => {
      const ctx = canvas.getContext("2d");
      const rect = canvas.getBoundingClientRect();
      if (ctx && rect.width > 0) {
        const dpr = window.devicePixelRatio || 1;
        canvas.width = Math.round(rect.width * dpr);
        canvas.height = Math.round(rect.height * dpr);
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, rect.width, rect.height);
        const index = rowOf(video.currentTime);
        const points = index >= 0 ? data.points[index] : undefined;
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
  }, [track.data, capture, copy, showSkeleton, videoUrl.data]);

  /** One frame forward or back, paused (buttons and arrow keys). */
  const step = (delta: number) => {
    const video = videoRef.current;
    if (!video) return;
    video.pause();
    if (copy) {
      const last = Math.max(0, copy.ts.length - 1);
      const k = Math.min(last, Math.max(0, frameAt(video.currentTime, copy.fps) + delta));
      video.currentTime = frameTime(k, copy.fps);
    } else {
      video.currentTime = Math.max(0, video.currentTime + delta / fps);
    }
  };
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      step(e.key === "ArrowLeft" ? -1 : 1);
    }
  };

  const stageStyle = { aspectRatio: `${capture.camera.width} / ${capture.camera.height}` };
  return (
    <div className="stack">
      <div
        className="stage"
        style={stageStyle}
        tabIndex={0}
        onKeyDown={onKeyDown}
        data-testid="replay-stage"
      >
        {videoUrl.data && (
          <video
            ref={videoRef}
            src={videoUrl.data}
            controls
            muted
            playsInline
            onError={() => {
              setUnplayable(true);
            }}
          />
        )}
        <canvas ref={canvasRef} style={{ pointerEvents: "none" }} />
      </div>
      <div className="playback-controls">
        <label className="inline">
          {t("playback.speed")}
          <select
            value={speed}
            onChange={(e) => {
              setSpeed(Number(e.target.value));
            }}
          >
            {SPEEDS.map((s) => (
              <option key={s} value={s}>
                {t("playback.rate", { rate: String(s).replace(".", ",") })}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          onClick={() => {
            step(-1);
          }}
        >
          {t("playback.previousFrame")}
        </button>
        <button
          type="button"
          onClick={() => {
            step(1);
          }}
        >
          {t("playback.nextFrame")}
        </button>
        <label className="inline">
          <input
            type="checkbox"
            checked={showSkeleton}
            onChange={(e) => {
              setShowSkeleton(e.target.checked);
            }}
          />
          {t("playback.skeleton")}
        </label>
      </div>
      {unplayable && capture.has_playback && (
        <p className="error" role="alert">
          {t("playback.unplayable")}
        </p>
      )}
      {!capture.has_playback && (
        <div className="stack" aria-live="polite" data-testid="prepare-playback">
          <p className="muted">
            {t(unplayable ? "playback.prepareUnplayable" : "playback.prepareHint")}
          </p>
          {prepare.running ? (
            <>
              <span>
                {t("playback.preparing", { percent: Math.round(prepare.progress * 100) })}
              </span>
              <div
                className="progress"
                role="progressbar"
                aria-valuenow={Math.round(prepare.progress * 100)}
              >
                <div style={{ width: `${String(prepare.progress * 100)}%` }} />
              </div>
            </>
          ) : (
            <div>
              <button type="button" onClick={prepare.start}>
                {t("playback.prepare")}
              </button>
            </div>
          )}
          {prepare.error !== null && (
            <p className="error" role="alert">
              {t("playback.failed", { message: prepare.error })}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
