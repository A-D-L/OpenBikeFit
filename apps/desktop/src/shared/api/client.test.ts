import { fakeEngine, SESSION } from "../../test/fakeEngine";
import { ApiError } from "./client";
import { decodePreview, protocols, WS_PROTOCOL } from "./ws";

describe("EngineClient", () => {
  it("sends the session secret as a bearer token", async () => {
    const { client, calls } = fakeEngine();
    const sessions = await client.sessions();
    expect(sessions).toHaveLength(1);
    expect(calls[0]?.headers.Authorization).toBe("Bearer secret");
    expect(calls[0]?.path).toBe("/sessions");
  });

  it("turns problem+json answers into ApiError", async () => {
    const { client } = fakeEngine();
    const error = await client.session("missing").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).code).toBe("not_found");
    expect((error as ApiError).status).toBe(404);
  });

  it("posts JSON bodies and accepts 204", async () => {
    const { client, calls } = fakeEngine({
      "POST /analyses": () => ({ status: 202, body: { id: "j1", status: "queued", progress: 0 } }),
      [`DELETE /sessions/${SESSION.session.id}`]: () => ({ status: 204 }),
    });
    const job = await client.analyze({ video_path: "C:/v.mp4", keep_video: false });
    expect(job.id).toBe("j1");
    expect(calls[0]?.body).toEqual({ video_path: "C:/v.mp4", keep_video: false });
    await expect(client.deleteSession(SESSION.session.id)).resolves.toBeUndefined();
  });

  it("builds video URLs from tickets, without the secret", async () => {
    const { client } = fakeEngine({
      "POST /captures/c1/video-ticket": () => ({
        status: 200,
        body: { url: "/captures/c1/video?ticket=abc", expires_in_s: 600 },
      }),
    });
    const url = await client.videoUrl("c1");
    expect(url).toBe("http://127.0.0.1:4242/captures/c1/video?ticket=abc");
    expect(url).not.toContain("secret");
  });
});

describe("WebSocket helpers", () => {
  it("puts the token in a sub-protocol", () => {
    expect(protocols("s")).toEqual([WS_PROTOCOL, "token.s"]);
  });

  it("decodes the binary preview format", async () => {
    const header = { v: 1, frame_id: 7, ts_source: 1.5, width: 4, height: 2, jpeg_width: 4,
      jpeg_height: 2, side: "left", points: null };
    const json = new TextEncoder().encode(JSON.stringify(header));
    const jpeg = new Uint8Array([0xff, 0xd8, 0xff, 0xd9]);
    const buffer = new ArrayBuffer(4 + json.length + jpeg.length);
    new DataView(buffer).setUint32(0, json.length, true);
    new Uint8Array(buffer, 4).set(json);
    new Uint8Array(buffer, 4 + json.length).set(jpeg);

    const frame = decodePreview(buffer);
    expect(frame.header.frame_id).toBe(7);
    expect(frame.jpeg.type).toBe("image/jpeg");
    expect(new Uint8Array(await frame.jpeg.arrayBuffer())).toEqual(jpeg);
  });
});
