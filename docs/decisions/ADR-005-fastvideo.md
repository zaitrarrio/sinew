# ADR-005: FastVideo paints final code2video frames

**Status:** Superseded by ADR-006 · **Date:** 2026-12-27

## Context
Sinew controls motion exactly but its skin is stylised. A video model is the reverse.

## Decision
Sinew exports a depth video at 16 fps, 832x480, in clips of up to 81 frames, plus one lit still.
FastVideo's `Wan2.1-Fun-1.3B-Control` generates the final frames from them (`tools/finish.py`).
This applies to video only. Live avatars keep using Sinew's own renderer.

## Alternatives considered
- **fastvideo-rs:** preferred long term. At commit 2abe67b its Fun Control path takes a single control
  frame, injected into the first latent frame, so motion after that is not controlled.
- **FastH3 OmniRef:** accepts reference video and gives better output, but as a reference to follow
  loosely rather than a per-frame control. Worth testing against depth control.
- **Wan-VACE:** FastVideo's support matrix lists it as unsupported.

## Consequences
- The still guides appearance through an image encoder. It is not used as an exact first frame.
- Clips are generated separately, so identity can shift at a cut. Prefer shots under five seconds.
- Next: add per-frame control latents to fastvideo-rs, then switch `finish.py` over.
