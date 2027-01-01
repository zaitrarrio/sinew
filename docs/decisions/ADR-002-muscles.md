# ADR-002: Muscles are the control surface; sculpted shapes are the output

**Status:** Accepted · **Date:** 2026-12-27

## Context
MHR's 72 expression shapes follow FACS: they describe visible actions, not muscles. Controls should be
anatomical, so that an agent or tracker can say "contract zygomaticus" and get plausible interactions.

## Decision
Named muscles (paired muscles have `_L` and `_R`) map to shapes through a sparse, hand-authored table in
`crates/core/src/muscles.rs`. On top of the linear map:

- **Activation dynamics:** first-order, 15 ms rise and 50 ms fall (typical Hill-type constants).
- **Antagonists:** masseter opposes jaw opening, and orbicularis oculi overrides levator palpebrae.
- **Limits:** every shape weight stays within 0..1. The `lipsToward` shapes offset an open jaw, so they never
  exceed `jawDrop`; without that limit the lower lip passes through the upper.

## Consequences
- This is muscle-*driven*, not muscle-*simulated*: no fibre forces, volume or sliding tissue.
- The gains are authored by eye against anatomy references, not fitted to EMG or scans.
- Fitting gains to capture data, or swapping in a finite-element face, needs no change to control files.
