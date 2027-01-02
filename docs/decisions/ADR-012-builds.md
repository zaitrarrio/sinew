# ADR-012: People have builds

**Status:** Accepted · **Date:** 2027-01-02 · Extends ADR-010 and ADR-011

## Context
Until now everyone was MHR's average person, which is an average over men and women: 173 cm tall, with shoulders
35 cm from joint to joint and a 103 cm waist. Dressed, that reads as a soft body of no particular sex. `identity` cannot
mend it. Its weights move flesh by up to 3 cm, but how wide a person's shoulders are and how long the legs is a
matter of bones, and MHR keeps bones in other parameters that Sinew did not have.

## Decision
A scene with a `body` may say how this person's bones differ from the average, in cm:

```json
"build": { "shoulders": 3.5, "thighs": 3.0, "shins": 1.9, "hands": 1.8 }
```

| Part | What grows |
|---|---|
| `shoulders`, `hips` | the distance between the two joints |
| `torso`, `neck`, `upper_arms`, `forearms`, `thighs`, `shins`, `hands` | the length |

- **The bones are MHR's own parameters**, in the asset as cm, so a built person matches Meta's model as exactly as the average one.
- **They act as a rest pose.** They are added to the joints before any posture, so cloth, hair, held things, every channel and
  every take work on every build. Without `build` nothing changes, to the last bit.
- **Feet stay on the floor.** Longer legs raise the hips. A key keeps its own size in a larger hand.
- **The sweater hangs on the person who wears it.** `tools/dress.py` hung it on the average person's chest and belly, and on a
  flat stomach that drape stood off as a belly of its own. `crates/core/src/cloth.rs` now hangs it again for everyone who is not
  average, by the same rule.
- **A take names a build:** `Take(voice, body="man")`. `body=True` is still the average person. Framings such as
  `on="waist"` move to this person's height. Points given in cm do not.

### The man
`man` in `tools/posture.py` is fitted, not drawn. `tools/fit_build.py` measures MHR's body the way ANSUR II measures people
(Gordon et al., US Army, 2012; public domain) and solves for bones and `identity` together, with a pull toward the average.
The goal is the mean of the 59 men in it aged 25 to 35 with a BMI of 22 to 26, at least 174 cm tall and with a chest at least
17 cm larger than the waist.

| cm | Average person | The man | The survey's men |
|---|---|---|---|
| Height | 172.7 | 180.2 | 180.1 |
| Shoulders, across the arms | 45.8 | 49.6 | 50.4 |
| Shoulders, joint to joint | 35.2 | 38.7 | 38.4 |
| Chest, around | 107.1 | 101.8 | 102.9 |
| Waist, around | 103.2 | 83.2 | 83.4 |
| Hips, around | 108.8 | 96.0 | 97.0 |
| Hips, across | 40.9 | 35.8 | 33.2 |
| Crotch, above the floor | 80.3 | 85.8 | 88.0 |
| Upper arm, shoulder to elbow | 25.7 | 27.5 | 27.6 |
| Forearm, elbow to wrist | 27.0 | 27.6 | 27.6 |
| Hand, wrist to fingertip | 17.8 | 19.5 | 19.7 |

He is broader at the hips and shorter in the legs than they are, because MHR's shapes cannot follow all of it at once.

The face is the same as before: `identity` weights 1 to 20 stop at the neck.

## Alternatives considered
- **`"build": "man"` in the core:** shorter scenes, but every new person would be a new release of the engine.
- **Scaling the whole mesh:** taller, and still the same shape.
- **Setting the weights by eye:** there are 29 of them, without names, and each moves everything at once.
- **MHR's 68 scale parameters under their own names:** complete, but half are finger joints, and the units are of ten kinds.

## Consequences
- `assets/body.sinew` carries the nine parts. `head.sinew` does not, and a head scene with a `build` is refused.
- Places such as `offer` are angles. Longer arms reach further, so a shot of a hand must be framed for the build.
- Shoes keep their size.
- One build ships. Others need only a new choice of rows from the survey.
