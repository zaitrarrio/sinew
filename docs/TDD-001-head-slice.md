# TDD-001: Head-and-shoulders slice

Pairs with ADR-001 to ADR-004. Tests are written before the code they cover.

| # | Requirement | Test | Pass limit |
|---|---|---|---|
| T1 | The rig reproduces MHR | Rust vs Meta's PyTorch model on random identity, expression and pose | max error 0.01 mm |
| T2 | Muscle map is sound | every shape exists, stays in 0..1, antagonists oppose, L/R mirror | exact |
| T3 | Activation dynamics | rise and fall reach 63% at 15 ms and 50 ms | 1 tick |
| T4 | Seeking equals playing | cached frame N vs a fresh run to N | bit-exact |
| T5 | Hair roots stay on the scalp | root vs barycentric surface point, through head shake and brow raise | bit-exact |
| T6 | Hair is stable | no NaN, segments stretch under 2%, no node more than 1 mm inside the head | as stated |
| T7 | Rod physics is right | cantilever tip sag vs Euler-Bernoulli beam theory | 5% |
| T8 | Same face in both profiles | video vs live vertices from one control file | bit-exact |
| T9 | Same result in browser | hash of native vs WASM geometry | bit-exact |
| T10 | Server stream works | headless Chrome decodes frames and a control changes the picture | end to end |
| T11 | Browser version works | headless Chrome renders with WebGPU, no console errors | end to end |
| T12 | 60 fps on the target GPU | bench page | needs real GPU hardware |

Out of scope: finite-element skin, strand contact, lip-sync (see TDD-002), webcam tracking, body below the shoulders (see TDD-003).
