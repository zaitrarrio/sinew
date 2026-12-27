// T9: the WASM build must compute exactly what the native build does.
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import init, { fingerprint } from "../web/src/pkg/sinew_web.js";

const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url));
await init({ module_or_path: read("web/src/pkg/sinew_web_bg.wasm") });
const wasm = fingerprint(read("assets/head.sinew"), read("scenes/hello.json").toString());
const native = execFileSync("target/release/sinew", ["fingerprint", "scenes/hello.json"]).toString().trim();
console.log(`native ${native}\nwasm   ${wasm}`);
if (native !== wasm) {
  console.error("FAIL: native and WASM geometry differ");
  process.exit(1);
}
