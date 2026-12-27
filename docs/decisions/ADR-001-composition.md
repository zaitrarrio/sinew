# ADR-001: Compose the human from independent layers, evaluated by one core

**Status:** Accepted · **Date:** 2026-12-27

## Context
Sinew has two jobs: code2video (offline, any frame on demand) and live avatars (interactive).
Live avatars must run both in the viewer's browser and on our GPUs as a video stream.
No single published model covers body, facial muscle and hair, so the layers must be composed.

## Decision
One Rust crate (`sinew-core`) turns `asset + identity + controls + time` into geometry. It has no GPU,
clock, thread or I/O dependency. Everything else is a shell around it.

| Stage | Input | Output |
|---|---|---|
| Identity | 45 MHR shape weights | neutral head |
| Muscles | activations 0..1 | 72 MHR expression weights |
| Rig | neck and head angles | pose correctives, then linear blend skinning |
| Hair | scalp triangles, head motion, wind | guide rods |
| Render | the above | beauty, depth, normal, ID |

A stage reads only earlier stages' output. The three shells are `cli` (files), `stream` (server GPU to
H.264) and `web` (WASM + WebGPU). All three draw through `sinew-render` (wgpu).

- **Base mesh: MHR LOD1, head crop.** Apache-2.0, with sculpted expression shapes. MHR is a sealed skin,
  so the converter removes the flat caps over eyes and mouth and adds eyeballs, teeth, tongue and a mouth cavity.
- **Deformation runs on the CPU.** The crop is small, and it lets one implementation serve every target.
- **Determinism:** all transcendental maths goes through `libm`, with no fused multiply-add and no
  threads in the solver, so native and WASM builds agree bit for bit.
- **Time:** simulation advances in fixed 1/120 s ticks. Video bakes ticks into a cache and seeks into it.

## Alternatives considered
- **Two engines (Blender for video, three.js for live):** quicker to start, but faces would diverge. Rejected.
- **Anny as the base:** more procedural identity controls, weaker face. Can still be fitted to MHR offline.
- **Vertex work in compute shaders:** faster on large meshes, but drivers differ in rounding, which breaks determinism.

## Consequences
- A shape or muscle fix lands in video, server and browser at once.
- WebGPU is required in the browser. Clients without it use the server stream.
- Finite-element close-ups are not part of this slice. They would replace the Muscles stage's output.
