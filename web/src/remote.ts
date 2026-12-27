import { type Avatar, type Events, png } from "./avatar";
import { codecOf } from "./h264";

type FromServer = { type: "ready"; width: number; height: number; fps: number } | { type: "error"; message: string };

/** Play a character rendered by `sinew-stream`. */
export function openRemote(token: string, events: Events): Promise<Avatar> {
  if (!("VideoDecoder" in window)) {
    return Promise.reject(new Error("This browser cannot decode the stream (no WebCodecs)."));
  }
  const url = new URL("/stream", location.href);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(url);
  socket.binaryType = "arraybuffer";
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d", { alpha: false })!;

  return new Promise((resolve, reject) => {
    let ready = false;
    let closed = false;
    let [frames, received, since] = [0, 0, performance.now()];

    const fail = (message: string) => {
      if (closed) return;
      closed = true;
      socket.close();
      if (decoder.state !== "closed") decoder.close();
      if (ready) events.failed(message);
      else reject(new Error(message));
    };
    const decoder = new VideoDecoder({
      output(frame) {
        context.drawImage(frame, 0, 0, canvas.width, canvas.height);
        frame.close();
        frames++;
        const now = performance.now();
        if (now - since > 500) {
          const seconds = (now - since) / 1000;
          const rate = (received * 8) / 1e6 / seconds;
          events.stats(`${(frames / seconds).toFixed(0)} fps, ${rate.toFixed(1)} Mbit/s, ${canvas.width}x${canvas.height}`);
          [frames, received, since] = [0, 0, now];
        }
      },
      error: (e) => fail(`The video could not be decoded: ${e.message}`),
    });
    const send = (message: object) => {
      if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message));
    };

    socket.onopen = () => send({ type: "hello", token });
    socket.onclose = () => fail(ready ? "The server closed the connection." : "Could not reach the streaming server.");
    socket.onmessage = ({ data }: MessageEvent<string | ArrayBuffer>) => {
      if (typeof data === "string") {
        const m = JSON.parse(data) as FromServer;
        if (m.type === "ready") {
          [canvas.width, canvas.height] = [m.width, m.height];
          ready = true;
          resolve(avatar);
        } else if (ready) {
          console.warn("sinew-stream:", m.message);
        } else {
          fail(`The server refused: ${m.message}.`);
        }
        return;
      }
      received += data.byteLength;
      const key = new Uint8Array(data, 0, 1)[0] === 1;
      const unit = new Uint8Array(data, 1);
      if (decoder.state === "unconfigured") {
        const codec = key ? codecOf(unit) : undefined;
        if (!codec) return;
        decoder.configure({ codec, optimizeForLatency: true });
      }
      if (decoder.state === "configured") {
        decoder.decode(new EncodedVideoChunk({ type: key ? "key" : "delta", timestamp: performance.now() * 1000, data: unit }));
      }
    };

    const avatar: Avatar = {
      canvas,
      control: (patch) => send({ type: "control", patch }),
      camera: (orbit, elevation, distance) => send({ type: "camera", orbit, elevation, distance }),
      idle: (on) => send({ type: "idle", on }),
      play: () => send({ type: "play" }),
      still: () => png(canvas),
      close() {
        closed = true;
        socket.close();
        if (decoder.state !== "closed") decoder.close();
      },
    };
  });
}
