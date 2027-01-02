# TDD-003: The whole body

Pairs with ADR-010 to ADR-012. Tests B1 to B8 and B10 to B17 are in `crates/core/tests/body.rs`; B9 is in `e2e/fingerprint.mjs`.

| # | Requirement | Test | Pass limit |
|---|---|---|---|
| B1 | The body rig reproduces MHR | Rust vs Meta's PyTorch model on random identity, build, expression and full-body pose | max error 0.01 mm |
| B2 | Channels do what their names say | hand, head, chest and foot move the stated way; a T-pose arm is straight and level | as stated |
| B3 | Planted feet stay planted | soles while the hips shift, drop, twist and bend; and for an extreme `identity` | slip 0.1 mm, floor 0.5 mm |
| B4 | Left and right mirror | hands and feet of mirrored postures | 0.5 mm |
| B5 | The default is a person at ease | hands hang beside the thighs and clear of them, feet under the hips, head over the middle | gap over 3 mm |
| B6 | The person is always dressed | the asset holds no skin except on head, neck and hands | exact |
| B7 | Scenes drive the body | names, limits and sides resolve; frame N equals a fresh run to N; a head asset is refused with a reason | bit-exact |
| B8 | Channels are sound | unique names, rest within limits, finite geometry at both ends of every channel | exact |
| B9 | Same result in browser | hash of native vs WASM geometry for `scenes/standing.json`, `scenes/holding.json` and `scenes/man.json` | bit-exact |
| B10 | A held key lies in the palm | gap to the skin with an open hand, in either hand, for three identities and with the arm anywhere | 0 to 2 mm |
| B11 | A fist hides the key | share of the key behind fingers, seen looking into the palm, with an open and a closed hand | under 2%; over 70% |
| B12 | Held things are checked | unknown hand or object; a head asset; a scene without any | named in the message; same mesh as before |
| B13 | Every build stands | soles, and the bend of the knees, with each part at both limits and for the man | floor 0.5 mm; knees as the average person's, 1 degree |
| B14 | A build changes what it names | distance between joints for every part, and the key's length in a larger hand | 0.1 mm; the curved torso 5% |
| B15 | The man is a man's size | height without shoes, shoulders and arms hanging, from `scenes/man.json`, against ANSUR II's men | 1 cm; 1.5 cm |
| B16 | Builds are checked | unknown part, out of limits, without `body`, a person cast without it | named in the message |
| B17 | Cloth hangs by one rule | the engine's sweater against `tools/dress.py`'s, on the average person | 0.2 mm |

Head scenes must not change: T1 to T9 stay as they are, and `assets/head.sinew` rebuilds byte for byte.

Out of scope: simulated cloth, hands that avoid the body, objects that change hands, a live body, walking.
