import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type MouseEvent } from "react";
import { useTranslation } from "react-i18next";

import type { StillFrame } from "../../shared/api/client";
import { useEngine } from "../../shared/api/context";
import type { ScaleOut } from "../../shared/api/types";
import { formatNumber } from "../../shared/format";
import { fitContain } from "../../shared/overlay/skeleton";

/** Default reference: a common crank length (ISO practice: centre of BB to pedal axle). */
export const DEFAULT_REFERENCE_MM = 172.5;

export type SourcePoint = [number, number];

/** Map a click on a box that letterboxes the image to source pixels; null outside the image. */
export function toSourcePoint(
  clientX: number,
  clientY: number,
  rect: { left: number; top: number; width: number; height: number },
  sourceWidth: number,
  sourceHeight: number,
): SourcePoint | null {
  const fit = fitContain(sourceWidth, sourceHeight, rect.width, rect.height);
  const x = (clientX - rect.left - fit.offsetX) / fit.scale;
  const y = (clientY - rect.top - fit.offsetY) / fit.scale;
  if (!(x >= 0 && y >= 0 && x <= sourceWidth && y <= sourceHeight)) return null;
  return [x, y];
}

/** Where the frames come from: a file before analysis, or a capture's stored video. */
export type FrameSource = { kind: "file"; path: string } | { kind: "capture"; id: string };

function loadFrame(
  engine: ReturnType<typeof useEngine>,
  source: FrameSource,
  timeS: number,
): Promise<StillFrame> {
  return source.kind === "file"
    ? engine.videoFrame(source.path, timeS)
    : engine.captureFrame(source.id, timeS);
}

export function CalibrationPanel({
  source,
  onApply,
  onClose,
}: {
  source: FrameSource;
  onApply: (mmPerPx: number) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const engine = useEngine();
  const [timeS, setTimeS] = useState(0);
  const [points, setPoints] = useState<SourcePoint[]>([]);
  const [lengthText, setLengthText] = useState(String(DEFAULT_REFERENCE_MM));

  const frame = useQuery({
    queryKey: ["calibration-frame", source, timeS],
    queryFn: () => loadFrame(engine, source, timeS),
  });
  const imageUrl = useMemo(
    () => (frame.data ? URL.createObjectURL(frame.data.blob) : null),
    [frame.data],
  );
  useEffect(
    () => () => {
      if (imageUrl) URL.revokeObjectURL(imageUrl);
    },
    [imageUrl],
  );

  const scale = useMutation({
    mutationFn: (body: { a: SourcePoint; b: SourcePoint; length_mm: number }) =>
      engine.calibrate(body),
  });
  const length = Number(lengthText.replace(",", "."));
  const [a, b] = points;
  useEffect(() => {
    if (a && b && length > 0) scale.mutate({ a, b, length_mm: length });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- run when the inputs change only
  }, [a, b, length]);

  const click = (e: MouseEvent<HTMLDivElement>) => {
    const data = frame.data;
    if (!data) return;
    const p = toSourcePoint(
      e.clientX,
      e.clientY,
      e.currentTarget.getBoundingClientRect(),
      data.width,
      data.height,
    );
    if (p) setPoints((prev) => (prev.length >= 2 ? [p] : [...prev, p]));
  };

  const result: ScaleOut | undefined = points.length === 2 ? scale.data : undefined;
  const width = frame.data?.width ?? 1;
  const height = frame.data?.height ?? 1;
  const duration = frame.data?.durationS ?? 0;

  return (
    <section className="card stack" aria-label={t("calibration.title")}>
      <h2>{t("calibration.title")}</h2>
      <p className="muted">{t("calibration.help")}</p>
      {duration > 0 && (
        <label>
          {t("calibration.time", { time: formatNumber(timeS, 1) })}
          <input
            type="range"
            min={0}
            max={duration}
            step={0.1}
            value={timeS}
            onChange={(e) => {
              setTimeS(Number(e.target.value));
              setPoints([]);
            }}
          />
        </label>
      )}
      <div
        className="stage"
        style={{ cursor: "crosshair", aspectRatio: `${width} / ${height}` }}
        onClick={click}
        data-testid="calibration-stage"
      >
        {imageUrl && <img src={imageUrl} alt="" />}
        <svg
          viewBox={`0 0 ${width} ${height}`}
          preserveAspectRatio="xMidYMid meet"
          style={{ position: "absolute", inset: 0, width: "100%", height: "100%" }}
          aria-hidden="true"
        >
          {a && b && (
            <line
              x1={a[0]}
              y1={a[1]}
              x2={b[0]}
              y2={b[1]}
              stroke="#C8F03C"
              strokeWidth={width / 400}
            />
          )}
          {points.map(([x, y], i) => (
            <circle key={i} cx={x} cy={y} r={width / 150} fill="#C8F03C" />
          ))}
        </svg>
      </div>
      <div className="row">
        <label>
          {t("calibration.length")}
          <input
            inputMode="decimal"
            value={lengthText}
            onChange={(e) => {
              setLengthText(e.target.value);
            }}
          />
        </label>
        <span className="muted">{t("calibration.points", { count: points.length })}</span>
        <button
          type="button"
          onClick={() => {
            setPoints([]);
          }}
        >
          {t("calibration.reset")}
        </button>
      </div>
      {result && (
        <p data-testid="calibration-result">
          {t("calibration.result", {
            mmPerPx: formatNumber(result.mm_per_px, 3),
            px: formatNumber(result.length_px),
          })}
        </p>
      )}
      {scale.error && (
        <p className="error" role="alert">
          {t("common.error", { message: scale.error.message })}
        </p>
      )}
      <div className="row">
        <button
          type="button"
          className="primary"
          disabled={!result}
          onClick={() => {
            if (result) onApply(result.mm_per_px);
          }}
        >
          {t("calibration.apply")}
        </button>
        <button type="button" onClick={onClose}>
          {t("calibration.cancel")}
        </button>
      </div>
    </section>
  );
}
