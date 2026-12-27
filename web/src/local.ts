import init, { Avatar as Core } from "./pkg/sinew_web";
import { type Avatar, type Events, png } from "./avatar";

async function bytes(url: string): Promise<Uint8Array> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`Could not load ${url} (${r.status}).`);
  return new Uint8Array(await r.arrayBuffer());
}

/** Largest canvas drawn, in pixels. Hair is expensive, and more is not visible. */
const MAX_PIXELS = 1920 * 1200;

/** Run the character in this page with WASM and WebGPU. */
export async function openLocal(host: HTMLElement, events: Events): Promise<Avatar> {
  if (!("gpu" in navigator)) {
    throw new Error("This browser has no WebGPU. Choose Server GPU instead.");
  }
  const [asset, scene] = await Promise.all([bytes("/data/head.sinew"), bytes("/data/hello.json"), init()]);
  const canvas = document.createElement("canvas");
  let core: Core | undefined;
  let request = 0;
  let sized = "";
  let closed = false;

  const size = (): [number, number] => {
    const w = Math.max(2, host.clientWidth * devicePixelRatio);
    const h = Math.max(2, host.clientHeight * devicePixelRatio);
    const k = Math.min(1, Math.sqrt(MAX_PIXELS / (w * h)));
    return [Math.round(w * k), Math.round(h * k)];
  };
  [canvas.width, canvas.height] = size();
  sized = size().join();
  core = await Core.create(canvas, asset, new TextDecoder().decode(scene));

  let last = performance.now();
  let since = last;
  let [frames, ticks, simulate] = [0, 0, 0];
  const loop = (now: number) => {
    if (closed || !core) return;
    request = requestAnimationFrame(loop);
    try {
      const want = size();
      if (want.join() !== sized) {
        sized = want.join();
        core.resize(...want);
      }
      const start = performance.now();
      core.simulate(Math.max(0, now - last) / 1000);
      simulate += performance.now() - start;
      ticks++;
      if (core.draw()) frames++;
    } catch (e) {
      closed = true;
      cancelAnimationFrame(request);
      events.failed(e instanceof Error ? e.message : String(e));
      return;
    }
    last = now;
    if (now - since > 500) {
      const fps = (frames * 1000) / (now - since);
      events.stats(`${fps.toFixed(0)} fps, ${(simulate / ticks).toFixed(1)} ms simulation, ${canvas.width}x${canvas.height}`);
      [frames, ticks, simulate, since] = [0, 0, 0, now];
    }
  };
  request = requestAnimationFrame(loop);

  return {
    canvas,
    control: (patch) => core?.control(JSON.stringify(patch)),
    camera: (o, e, d) => core?.set_camera(o, e, d),
    idle: (on) => core?.set_idle(on),
    play: () => core?.play(),
    async still() {
      if (!core) throw new Error("The avatar is not running.");
      const copy = document.createElement("canvas");
      [copy.width, copy.height] = [canvas.width, canvas.height];
      const pixels = (await core.still()) as Uint8ClampedArray<ArrayBuffer>;
      copy.getContext("2d")!.putImageData(new ImageData(pixels, copy.width, copy.height), 0, 0);
      return png(copy);
    },
    close() {
      closed = true;
      cancelAnimationFrame(request);
      core?.free();
      core = undefined;
    },
  };
}
