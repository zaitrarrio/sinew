import type { Avatar, Events, Patch } from "./avatar";
import { openRemote } from "./remote";

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const [frame, status, stats] = [$("frame"), $("status"), $("stats")];

/** Muscles offered as sliders. A paired name moves both sides. */
const MUSCLES: [name: string, label: string][] = [
  ["zygomaticus_major", "Zygomaticus major: smile"],
  ["orbicularis_oculi_orbital", "Orbicularis oculi: squint"],
  ["frontalis_medial", "Frontalis, inner: worry"],
  ["frontalis_lateral", "Frontalis, outer: brow raise"],
  ["corrugator", "Corrugator: frown"],
  ["levator_labii_alaeque_nasi", "Levator alaeque nasi: sneer"],
  ["levator_labii", "Levator labii: upper lip"],
  ["depressor_anguli_oris", "Depressor anguli oris: sadness"],
  ["mentalis", "Mentalis: chin"],
  ["orbicularis_oris_peripheral", "Orbicularis oris: pucker"],
  ["risorius", "Risorius: wide mouth"],
  ["digastric", "Digastric: open jaw"],
];
const PRESETS: Record<string, Record<string, number>> = {
  Neutral: {},
  Smile: { zygomaticus_major: 0.85, orbicularis_oculi_orbital: 0.55, levator_labii: 0.2 },
  Surprise: { frontalis_medial: 0.95, frontalis_lateral: 0.95, digastric: 0.5 },
  Anger: { corrugator: 1, levator_labii_alaeque_nasi: 0.35, orbicularis_oculi_orbital: 0.35, mentalis: 0.3 },
  Sadness: { frontalis_medial: 0.9, depressor_anguli_oris: 0.75, mentalis: 0.5, corrugator: 0.3 },
  Disgust: { levator_labii_alaeque_nasi: 0.95, levator_labii: 0.4, corrugator: 0.4 },
};

let avatar: Avatar | undefined;
let attempt = 0;
const muscles: Record<string, number> = Object.fromEntries(MUSCLES.map(([n]) => [n, 0]));
const motion = { twist: 0, lean: 0, bend: 0, yaw: 0, pitch: 0, wind: 0 };
const view = { orbit: 0, elevation: 0, distance: 68 };

const patch = (): Patch => ({
  muscles,
  head: [motion.twist, motion.lean, motion.bend],
  gaze: [motion.yaw, motion.pitch],
  wind: [motion.wind, 0, 0],
});
let queued = false;
/** Send at most one update per displayed frame. */
function push() {
  if (queued) return;
  queued = true;
  requestAnimationFrame(() => {
    queued = false;
    avatar?.control(patch());
    avatar?.camera(view.orbit, view.elevation, view.distance);
  });
}

function slider(host: HTMLElement, label: string, min: number, max: number, step: number, set: (v: number) => void) {
  const row = document.createElement("label");
  row.className = "slider";
  const name = document.createElement("span");
  name.textContent = label;
  const out = document.createElement("output");
  const input = document.createElement("input");
  Object.assign(input, { type: "range", min: String(min), max: String(max), step: String(step), value: "0" });
  const show = () => (out.textContent = Number(input.value).toFixed(step < 1 ? 2 : 0));
  input.oninput = () => {
    show();
    set(Number(input.value));
    push();
  };
  show();
  row.append(name, out, input);
  host.append(row);
  return (v: number) => {
    input.value = String(v);
    show();
  };
}

const showMuscle = new Map(
  MUSCLES.map(([name, label]) => [name, slider($("muscles"), label, 0, 1, 0.01, (v) => (muscles[name] = v))]),
);
const angle = (label: string, key: keyof typeof motion, limit: number) =>
  slider($("motion"), label, -limit, limit, 1, (v) => (motion[key] = v));
angle("Turn", "twist", 60);
angle("Tilt", "lean", 30);
angle("Nod", "bend", 35);
angle("Look left and right", "yaw", 30);
angle("Look up and down", "pitch", 24);
angle("Wind", "wind", 500);

for (const [name, pose] of Object.entries(PRESETS)) {
  const b = document.createElement("button");
  b.textContent = name;
  b.onclick = () => {
    for (const [m, show] of showMuscle) {
      muscles[m] = pose[m] ?? 0;
      show(muscles[m]);
    }
    push();
  };
  $("presets").append(b);
}
const play = document.createElement("button");
play.textContent = "Play demo take";
play.className = "play";
play.onclick = () => avatar?.play();
$("presets").append(play);
const save = document.createElement("button");
save.textContent = "Save still";
save.onclick = async () => {
  const picture = await avatar?.still();
  if (!picture) return;
  const link = document.createElement("a");
  link.href = URL.createObjectURL(picture);
  link.download = "sinew.png";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
};
$("presets").append(save);
const idle = $<HTMLInputElement>("idle");
idle.onchange = () => avatar?.idle(idle.checked);

frame.addEventListener("pointerdown", (down) => {
  if (!(down.target instanceof HTMLCanvasElement)) return;
  down.target.setPointerCapture(down.pointerId);
  const start = { ...view };
  const move = (e: PointerEvent) => {
    view.orbit = start.orbit - (e.clientX - down.clientX) * 0.3;
    view.elevation = Math.max(-30, Math.min(45, start.elevation + (e.clientY - down.clientY) * 0.2));
    push();
  };
  const end = () => {
    frame.removeEventListener("pointermove", move);
    frame.removeEventListener("pointerup", end);
    frame.removeEventListener("pointercancel", end);
  };
  frame.addEventListener("pointermove", move);
  frame.addEventListener("pointerup", end);
  frame.addEventListener("pointercancel", end);
});
frame.addEventListener(
  "wheel",
  (e) => {
    e.preventDefault();
    view.distance = Math.max(34, Math.min(140, view.distance * Math.exp(e.deltaY * 0.001)));
    push();
  },
  { passive: false },
);

const events: Events = {
  stats: (text) => (stats.textContent = text),
  failed: (message) => stop(message),
};
function stop(message: string) {
  avatar?.close();
  avatar = undefined;
  frame.replaceChildren();
  stats.textContent = "";
  status.textContent = message;
}

async function open(where: string) {
  const mine = ++attempt;
  $("access").hidden = where !== "server";
  stop(where === "server" ? "Connecting to the server" : "Growing hair");
  try {
    // The page must paint its message before the groom blocks it.
    await new Promise((r) => setTimeout(r, 50));
    const next =
      where === "server"
        ? await openRemote($<HTMLInputElement>("token").value, events)
        : await (await import("./local")).openLocal(frame, events);
    if (mine !== attempt) return next.close();
    avatar = next;
    frame.replaceChildren(next.canvas);
    status.textContent = "";
    next.idle(idle.checked);
    push();
  } catch (e) {
    if (mine === attempt) stop(e instanceof Error ? e.message : String(e));
  }
}

const where = () => document.querySelector<HTMLInputElement>("input[name=where]:checked")!.value;
for (const r of document.querySelectorAll<HTMLInputElement>("input[name=where]")) r.onchange = () => void open(where());
$<HTMLFormElement>("access").onsubmit = (e) => {
  e.preventDefault();
  void open("server");
};
void open(where());
