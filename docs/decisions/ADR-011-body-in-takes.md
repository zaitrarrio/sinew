# ADR-011: Takes direct the body, and a hand can hold a key

**Status:** Accepted · **Date:** 2027-01-01 · Extends ADR-009 and ADR-010

## Context
ADR-010 gave scenes a body with 62 channels. A take could not use it, so a line could not come with a shrug or a step
back. Raw channels are the wrong size for a director, or for a language model: one shrug is fourteen of them. Scenes
also need something to hold, because people act through objects.

## Decision
`Take(voice, body=True)` casts the whole person. Without it nothing changes, and existing takes compile to the same bytes.

| Call | What it does |
|---|---|
| `arm("R", "offer", 0.6)` | moves one arm, `"L"`, `"R"` or `"LR"`, toward a named place. Below 1 it stops on the way |
| `hand("R", "closed")` | shapes the fingers: loose, open, cradle, closed or point |
| `step(forward=-25)` | walks one step; the feet leave the floor one at a time |
| `pose(weight=0.6, spine_bend=8)` | sets any channels of `sinew channels`. What it does not name stays |
| `react("shrug")`, `react("sigh")` | as in ADR-009. The older reactions now reach the shoulders and breath too |
| `camera(…, on="waist", cut=True)` | frames the face, chest, waist, whole body or a point; cuts instead of gliding |

- **`look(0, 0)` stays the other person.** The neck undoes whatever the trunk does, so a slump does not lower the eyes.
- **Feelings have a stance**, and a mask hides little of it: people watch their faces, not their shoulders.
- **The body lives by itself.** It breathes, in before a line and out along it, sways, and beats time on stressed words.
- **A busy arm stays busy.** Reactions move an arm only as far as it hangs free, so a shrug does not drop an offered hand.
- **Joints do not start together.** The shoulder leads, then elbow, forearm and wrist, 20 to 40 ms apart.

`"holds": {"R": "key"}` in a scene, or `holds=` in a take, puts an object in a palm for the whole scene.

- **The object is part of the mesh.** Its vertices are added when the asset is loaded, fixed to the wrist. Every pass,
  the shadow, the fingerprint and the browser handle it with no code of their own.
- **The key is code**, about 1,100 vertices lofted in `crates/core/src/prop.rs`. It lies across the palm, where fingers close over it.
- **It rests on this person's palm.** The height is read from the skin, so every `identity` can hold it.

## Alternatives considered
- **Raw channels only:** complete, and still there as `pose`, but each gesture would have to be found again by eye.
- **Inverse kinematics to a point for hands:** needed to touch things. An offer or a reach is a shape, not a point.
- **Objects as files:** any prop, but one more format, loader and download for the first object. Add it with the second.
- **Objects with their own transform and draw call:** could be thrown or handed over, which no scene needs yet.

## Consequences
- An object cannot be put down, passed on or turned in the fingers.
- Places and stances are set by eye. They know nothing of the rest of the body, so odd combinations can cross it.
- A step keeps the facing. There is no walk cycle.
- A cut changes only the camera: the body and hair carry on, so two shots of one moment always match.
