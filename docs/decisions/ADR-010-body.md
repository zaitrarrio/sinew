# ADR-010: A whole, dressed person on the same core

**Status:** Accepted · **Date:** 2027-01-01

## Context
A head can talk, but much of acting is posture, weight and hands. MHR already covers the whole body, so the missing
parts are its asset, a way to pose it, feet that stay on the floor, clothes, and a camera that steps back.

## Decision
A scene with a `body` block plays on a second asset, `assets/body.sinew`. Scenes without one still load
`head.sinew` and give the same pixels as before.

| Part | How |
|---|---|
| Mesh | MHR LOD1 without the crop, with the same eyes, teeth and mouth. 28,149 vertices, 19.5 MB |
| Clothes | Sweater and trousers are cut out of MHR's skin, pushed off it, smoothed and hung. Shoes are lofted |
| Channels | 14 for the trunk and 24 for each side, in an animator's words (`sinew channels` lists them) |
| Legs | Two-bone inverse kinematics puts each foot where its `foot_*` channels say, whatever the hips do |
| Floor | A plane with the key light's shadow and a contact shadow where the soles press |

- **Channels are not MHR's parameters.** MHR's angles start from an A-pose and turn about axes that suit the mesh.
  Channels start from a person standing with hanging limbs: `arm_out` 90 is a T-pose. Twist, lean and bend have the
  signs of the `head` tracks. Every channel has limits and a rest value, and the rest values are a relaxed stance.
- **Feet lead, legs follow.** `weight` and the `pelvis_*` channels move the hips and the knees give. When a foot is out of
  reach the hips sink. `leg_free` releases a leg to plain joint angles, for a kick or a seat.
- **The right side is solved as a left side in a mirror**, because MHR's right limbs take the same angles.
- **Always dressed.** Skin under the clothes is not in the asset, so no pass and no shader fault can show it.
- **Clothes ride on the skin's weights, shapes and correctives.** They need no simulation, and T1's method still
  checks the rig exactly: with the stand-off removed, cloth lies on MHR's surface.
- **The shadow map follows the framing.** A face gets the resolution it always had; a whole person gets a coarser map.
- **Breath** is a shape on the chest and belly, and lifts the shoulders by 2 degrees.

## Alternatives considered
- **One asset for both:** the browser would download three times the data to draw a head. Rejected.
- **MHR's own parameters in scenes:** exact, but unreadable, and planted feet would need hand-written knees.
- **Simulated cloth:** better folds, but slow, and hard to keep equal between native and WASM. Left for later.
- **Painting clothes on the skin in the shader:** cheapest, but a sleeve or hem has no edge, and it would look undressed.

## Consequences
- Clothes stretch like skin. Deep bends show no folds, and a raised arm pulls the sweater's side with it.
- Nothing stops a hand from passing through the body: limits are per joint.
- Shoes keep their size and follow the foot sideways only, so every `identity` stands on the same floor.
- Live avatars stay head-only. The core costs 5.1 ms of a 60 fps frame for a body against 3.1 ms for a head
  (one core of the development machine), so a live body is possible later.
