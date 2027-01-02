// T9 and B9: the WASM build must compute exactly what the native build does, for a head and for a whole body.
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import init, { fingerprint } from "../web/src/pkg/sinew_web.js";

const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url));
await init({ module_or_path: read("web/src/pkg/sinew_web_bg.wasm") });
for (const [asset, scene] of [
  ["assets/head.sinew", "scenes/hello.json"],
  ["assets/body.sinew", "scenes/standing.json"],
  ["assets/body.sinew", "scenes/holding.json"],
  ["assets/body.sinew", "scenes/man.json"],
]) {
  const wasm = fingerprint(read(asset), read(scene).toString());
  const native = execFileSync("target/release/sinew", ["fingerprint", scene]).toString().trim();
  console.log(`${scene}\n  native ${native}\n  wasm   ${wasm}`);
  if (native !== wasm) {
    console.error("FAIL: native and WASM geometry differ");
    process.exitCode = 1;
  }
}
