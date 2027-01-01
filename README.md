# Sinew

One procedural human, driven by facial muscles, for two jobs: **code2video** and **live avatars**.
A single Rust core computes the face and hair. The same code renders video files, runs in the
browser with WebGPU, and streams from a server GPU. This slice covers head and shoulders.

## Quick start

Needs Rust 1.95+, Node 22+, pnpm, ffmpeg, [go-task](https://taskfile.dev) and a Vulkan, Metal or DX12 GPU.

```sh
task setup      # tools, dependencies, .env
task render     # out/hello.mp4
task dev        # web client on http://localhost:5173, server on :8080
```

`task --list` shows the rest. `task up GPU=1` runs the server in Docker on an NVIDIA host.

## Writing a scene

A scene is JSON: keys are `[seconds, value]`, eased between. See [scenes/hello.json](scenes/hello.json).

```json
{
  "version": 1, "fps": 30, "duration": 3,
  "blinks": [0.6],
  "muscles": { "zygomaticus_major": [[0.5, 0], [1.2, 0.8]], "corrugator_L": [[1.5, 0], [1.8, 0.5]] },
  "head": { "twist": [[0, -10], [3, 10]] },
  "hair": { "top": 7, "sides": 3, "curl": 0.5, "color": [0.05, 0.024, 0.012] }
}
```

- A paired muscle without `_L` or `_R` moves both sides. A misspelt name lists the closest matches.
- Angles are degrees, lengths cm, wind cm/s. `identity` takes up to 45 MHR shape weights.
- fps must divide 120, because the simulation ticks 120 times a second.

`task proxies` writes depth, normal and part-ID videos to guide a video model.

## Live-action output with fastvideo-rs

Sinew renders the performance; H3 reference-to-video re-creates it as live action on a RunPod GPU.
Set `RUNPOD_API_KEY` and `FV_REPO` in `.env`, then:

```sh
task finish PROMPT="Photograph of a young man in a dark knit sweater, warm side light, 85mm" -- --look face.jpg
```

It renders first, shows the maximum cost, asks, rents one RTX PRO 6000, writes `out/hello-h3/final.mp4` and
deletes the pod. `--try shaded --try normal` compares guides on one pod and writes `final-<name>.mp4` for each.
`--look` gives the
person's likeness with fastvideo-rs images from `tools-v0.1.112` (2027-01-01) on; the launcher takes the newest build
unless `FV_SERVE_IMAGE` pins one. `--resolution 480P` is the cheap first try. To use a server that is already running, call
`tools/finish.py` with `--base`. See [ADR-006](docs/decisions/ADR-006-h3-runpod.md).

## Live control

Browser and server avatars take the same patch; anything left out keeps its value:

```json
{ "muscles": { "digastric": 0.4 }, "head": [12, 0, -5], "gaze": [8, 0], "wind": [200, 0, 0] }
```

Over the WebSocket at `/stream`, send `{"type":"hello","token":"..."}` first, then
`{"type":"control","patch":{...}}`. Each binary reply is a flag byte (1 for a key frame) and an H.264 access unit.

## Layout

| Path | What it is |
|---|---|
| `crates/core` | Muscles, rig, hair and timing. Deterministic, no GPU |
| `crates/render` | wgpu renderer and WGSL shaders |
| `crates/cli` | `sinew render`, `fingerprint`, `bench` |
| `crates/stream` | WebSocket server and encoder |
| `crates/web`, `web` | WASM bindings and the TypeScript client |
| `tools/convert.py` | Builds the head asset from MHR |
| `docs` | Decisions and the [test plan](docs/TDD-001-head-slice.md) |

## Known limits

- Muscles blend sculpted shapes. There is no simulated tissue, so skin does not slide or wrinkle dynamically.
- Muscle gains were set by eye, not fitted to captured faces.
- Hair strands collide with the head but not with each other, and do not store twist.
- The browser version needs WebGPU. The server version needs WebCodecs and a low-loss network.
- Lip-sync and face tracking are not included; both would feed the live control patch.
