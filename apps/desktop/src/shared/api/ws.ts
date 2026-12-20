// WebSockets of the engine: reliable events (JSON) and the binary preview.
// The secret travels as a sub-protocol: browsers cannot set headers on WebSockets.
import type { EngineInfo } from "./engine";
import type { EventMessage, PreviewHeader } from "./types";

export const WS_PROTOCOL = "obf.v1";
const RECONNECT_MAX_MS = 5000;

export function protocols(secret: string): string[] {
  return [WS_PROTOCOL, `token.${secret}`];
}

export interface PreviewFrame {
  header: PreviewHeader;
  jpeg: Blob;
}

/** Split a preview message: uint32 LE header length | JSON header | JPEG bytes. */
export function decodePreview(buffer: ArrayBuffer): PreviewFrame {
  const view = new DataView(buffer);
  const length = view.getUint32(0, true);
  const start = 4;
  const json = new TextDecoder().decode(new Uint8Array(buffer, start, length));
  const header = JSON.parse(json) as PreviewHeader;
  const jpeg = new Blob([new Uint8Array(buffer, start + length)], { type: "image/jpeg" });
  return { header, jpeg };
}

export interface Subscription {
  close(): void;
}

/** Keep a WebSocket open, reconnecting with a capped back-off until closed. */
function keepOpen(
  url: string,
  secret: string,
  onMessage: (event: MessageEvent) => void,
  binary: boolean,
): Subscription {
  let socket: WebSocket | null = null;
  let closed = false;
  let delay = 250;

  const open = () => {
    socket = new WebSocket(url, protocols(secret));
    if (binary) socket.binaryType = "arraybuffer";
    socket.onopen = () => {
      delay = 250;
    };
    socket.onmessage = onMessage;
    socket.onclose = () => {
      if (closed) return;
      setTimeout(open, delay);
      delay = Math.min(delay * 2, RECONNECT_MAX_MS);
    };
  };
  open();
  return {
    close() {
      closed = true;
      socket?.close();
    },
  };
}

export function subscribeEvents(
  info: EngineInfo,
  onEvent: (event: EventMessage) => void,
): Subscription {
  return keepOpen(
    `${info.wsUrl}/ws/events`,
    info.secret,
    (e) => {
      if (typeof e.data === "string") onEvent(JSON.parse(e.data) as EventMessage);
    },
    false,
  );
}

export function subscribePreview(
  info: EngineInfo,
  onFrame: (frame: PreviewFrame) => void,
): Subscription {
  return keepOpen(
    `${info.wsUrl}/ws/preview`,
    info.secret,
    (e) => {
      if (e.data instanceof ArrayBuffer) onFrame(decodePreview(e.data));
    },
    true,
  );
}
