# ADR-003: One elastic-rod solver for both profiles

**Status:** Accepted · **Date:** 2026-12-27

## Context
The first proposal used Discrete Elastic Rods for video and an augmented mass-spring model for live use.
Two solvers would move the same hairstyle differently, which defeats a shared character.

## Decision
Use one Discrete Elastic Rods solver (after Bergou et al. 2008): bending is measured in a twist-free frame
carried from the root, stepped with implicit Euler and a direct banded solve per strand.
Profiles change guide count, rendered strand count and substeps, never the model.

- Stiffness comes from typical hair values: Young's modulus 3.9 GPa, radius 40 um, density 1.3 g/cm3.
- Roots are barycentric points on scalp triangles, so they cannot drift.
- Rendered strands keep their own shape and add the interpolated motion of the three nearest guides.
- Head collision uses a signed-distance grid built from the current identity.

## Alternatives considered
- **Position-based Cosserat rods** (Kugelstadt and Schoemer 2016): built first and rejected by test T7. At
  real hair stiffness, one sweep per substep left a 3 cm strand sagging 16 times further than beam theory.

## Consequences
- Stiffness is right at any step size, so the live profile can take one step per tick.
- Strands bend but do not store twist. Tight ringlets will unwind less realistically than they should.
- There is no strand-to-strand contact. Long, dense hair will look too thin when it piles up.
- Axial stiffness is cut to 2% of real hair to keep the system well scaled; test T6 bounds the stretch.
