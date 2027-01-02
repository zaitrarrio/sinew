//! Things a hand can hold (ADR-011). Each is a small mesh, built here and fixed to the wrist, so that from then on
//! it is part of the person.
use std::{collections::BTreeMap, sync::Arc};

use crate::{
    Error,
    asset::{Asset, region},
    body::Posture,
    err,
    head::{Geometry, Head},
    math::{V3, add, cos, cross, dot, norm, scale, sin, sub},
    muscles::SHAPES,
};

/// What a hand can hold.
pub const THINGS: [&str; 1] = ["key"];

/// Hand (`L` or `R`) to thing, as a scene writes it.
pub type Holds = BTreeMap<String, String>;

const TAU: f32 = std::f32::consts::TAU;

/// A closed surface, in cm, lying in the xy plane with z up.
#[derive(Default)]
pub struct Solid {
    pub points: Vec<V3>,
    pub faces: Vec<[u32; 3]>,
}

impl Solid {
    /// Join rows of equally many points. Each row is a closed loop; `around` also joins the last row to the first,
    /// and otherwise both ends are capped.
    fn loft(&mut self, rows: &[Vec<V3>], around: bool) {
        let (first, n) = (self.points.len() as u32, rows[0].len() as u32);
        let at = |row: usize, k: u32| first + (row % rows.len()) as u32 * n + k % n;
        self.points.extend(rows.iter().flatten());
        for r in 0..rows.len() - usize::from(!around) {
            for k in 0..n {
                let [a, b, c, d] = [at(r, k), at(r, k + 1), at(r + 1, k + 1), at(r + 1, k)];
                self.faces.extend([[a, b, c], [a, c, d]]);
            }
        }
        if !around {
            let last = rows.len() - 1;
            for k in 1..n - 1 {
                self.faces.extend([
                    [at(0, 0), at(0, k + 1), at(0, k)],
                    [at(last, 0), at(last, k), at(last, k + 1)],
                ]);
            }
        }
    }
}

/// Half the length of the key, and half its thickness at the bow.
const REACH: f32 = 3.0;
const THICK: f32 = 0.12;
/// The round end: its middle, its radius, and where the hole for a ring is.
const BOW: (f32, f32, f32) = (-1.75, 1.25, -2.36);

/// A house key with its tip toward +x and its cuts toward -y.
pub fn key() -> Solid {
    let mut out = Solid::default();

    // Loops from the hole to the rim, under the key and back over it: how far along, and z. The face is sunk a little inside a raised edge.
    let h = THICK;
    let face = [
        (0.0, h - 0.05),
        (0.05, h),
        (0.16, h),
        (0.20, h - 0.05),
        (0.80, h - 0.05),
        (0.84, h),
        (0.96, h),
        (1.0, h - 0.04),
    ];
    let circle = |(s, z): (f32, f32)| -> Vec<V3> {
        let (x, r) = (BOW.2 + (BOW.0 - BOW.2) * s, 0.30 + (BOW.1 - 0.30) * s);
        (0..48).map(|i| TAU * i as f32 / 48.0).map(|a| [x + r * cos(a), r * sin(a), z]).collect()
    };
    let rows: Vec<_> =
        face.iter().map(|(s, z)| (*s, -z)).chain(face.iter().rev().copied()).map(circle).collect();
    out.loft(&rows, true);

    // The blade: x, the height of its back, and the depth of its cuts.
    let blade = [
        (-0.60, 0.56, 0.56),
        (-0.22, 0.56, 0.56),
        (-0.16, 0.42, 0.42),
        (0.20, 0.42, 0.42),
        (0.44, 0.42, 0.18),
        (0.56, 0.42, 0.18),
        (0.78, 0.42, 0.34),
        (1.00, 0.42, 0.12),
        (1.12, 0.42, 0.12),
        (1.34, 0.42, 0.30),
        (1.50, 0.42, 0.20),
        (1.62, 0.42, 0.20),
        (1.82, 0.42, 0.36),
        (2.02, 0.42, 0.20),
        (2.14, 0.42, 0.20),
        (2.34, 0.42, 0.38),
        (2.60, 0.42, 0.38),
        (2.92, 0.16, 0.14),
        (REACH, 0.08, 0.06),
    ];
    let (t, b, g) = (0.10, 0.03, 0.05);
    let section = |(x, back, cuts): (f32, f32, f32)| -> Vec<V3> {
        let groove = |y: f32| y.min(back - b);
        [
            (back - b, t),
            (groove(0.22), t),
            (groove(0.18), t - g),
            (groove(0.07), t - g),
            (groove(0.03), t),
            (b - cuts, t),
            (-cuts, t - b),
            (-cuts, b - t),
            (b - cuts, -t),
            (groove(0.0), -t),
            (groove(0.04), g - t),
            (groove(0.12), g - t),
            (groove(0.16), -t),
            (back - b, -t),
            (back, b - t),
            (back, t - b),
        ]
        .map(|(y, z)| [x, y, z])
        .to_vec()
    };
    out.loft(&blade.map(section), false);
    out
}

/// Where the palm is, read from the bind pose of a hand.
struct Palm {
    wrist: usize,
    middle: V3,
    /// Toward the tip of something laid across it, sideways, and out of the palm.
    axes: [V3; 3],
    /// -1 on the right hand, which mirrors the left.
    flip: f32,
}

impl Palm {
    fn find(asset: &Asset, hand: &str) -> Result<Palm, Error> {
        let side = hand.to_lowercase();
        let bind = asset.bind();
        let joint = |name: &str| {
            let angle = asset.pose_names.iter().position(|n| *n == format!("{side}_{name}"));
            let link = asset.links.iter().find(|l| Some(l.angle) == angle);
            link.map(|l| l.joint)
                .ok_or_else(|| Error(format!("the body asset has no joint for {side}_{name}")))
        };
        let wrist = joint("wrist_rz")?;
        let [from, index, middle, little] =
            [wrist, joint("index1_rz")?, joint("middle1_rz")?, joint("pinky1_rz")?].map(|j| bind[j].t);
        let fingers = norm(sub(middle, from));
        let across = sub(index, little);
        let across = norm(sub(across, scale(fingers, dot(across, fingers))));
        let flip = if side == "l" { 1.0 } else { -1.0 };
        let out = scale(cross(fingers, across), flip);
        // From the root of the index finger down toward the heel of the hand, where closing fingers cover it.
        let along = norm(add(scale(across, -0.89), scale(fingers, -0.45)));
        Ok(Palm {
            wrist,
            middle: add(from, add(scale(fingers, 7.3), scale(across, -0.2))),
            axes: [along, scale(cross(out, along), flip), out],
            flip,
        })
    }
}

/// Fingers as they are when a palm shows what is on it.
const OPEN: [(&str, f32); 3] = [("index_curl", 0.06), ("fingers_curl", 0.08), ("thumb_curl", 0.05)];

/// Lay a thing on a palm and make it part of the person.
pub(crate) fn hold(head: Head, hand: &str, thing: &str) -> Result<Asset, Error> {
    if !["L", "R"].contains(&hand) {
        return err(format!("holds: a hand is `L` or `R`, not `{hand}`"));
    }
    let solid = match thing {
        "key" => key(),
        _ => return err(format!("holds: there is no `{thing}`; a hand can hold {}", THINGS.join(", "))),
    };
    let palm = Palm::find(&head.asset, hand)?;
    let Some(figure) = &head.asset.body else {
        return err("holds: this asset has no hands");
    };

    // The skin under the thing when the hand is open, as (along, sideways, height).
    let mut posture = Posture::default();
    for (name, v) in OPEN {
        posture.set(name, v)?;
    }
    let (pose, mut open) = (figure.rig.pose(&posture, [0.0; 6]), Geometry::default());
    head.evaluate(&[0.0; SHAPES], &pose, &mut open);
    let wrist = head.carry(&head.params(&pose), &pose)[palm.wrist];
    // The wrist enlarges what is fixed to it along with the hand, and a thing keeps its own size.
    let size = libm::exp2f(head.asset.rest[palm.wrist][6]);
    let wide = |x: f32| if x < 0.0 { BOW.1 } else { 0.56 } + 0.3;
    let under: Vec<V3> = (open.positions.iter().zip(&head.asset.region))
        .filter(|(_, r)| **r == region::SKIN)
        .map(|(p, _)| palm.axes.map(|a| size * dot(sub(wrist.unapply(*p), palm.middle), a)))
        .filter(|[x, y, z]| x.abs() < REACH + 0.3 && y.abs() < wide(*x) && (0.0..6.0).contains(z))
        .collect();
    if under.len() < 8 {
        return err("the body asset has no palm to lay a thing on");
    }
    // Lie as the skin slopes (least squares), and as low as the highest skin allows.
    let share = 1.0 / under.len() as f32;
    let c = under.iter().fold([0.0; 3], |s, p| add(s, scale(*p, share)));
    let mut m = [0.0f32; 5];
    for p in &under {
        let [x, y, z] = sub(*p, c);
        m = [m[0] + x * x, m[1] + x * y, m[2] + y * y, m[3] + x * z, m[4] + y * z];
    }
    let det = m[0] * m[2] - m[1] * m[1];
    let slope = [(m[3] * m[2] - m[4] * m[1]) / det, (m[4] * m[0] - m[3] * m[1]) / det];
    let over = |p: &V3| p[2] - slope[0] * p[0] - slope[1] * p[1];
    let height = under.iter().map(over).fold(f32::MIN, f32::max) + THICK;
    let [u, v, n] = palm.axes;
    let middle = add(palm.middle, scale(n, height / size));
    let up = norm(sub(n, add(scale(u, slope[0]), scale(v, slope[1]))));
    let along = norm(add(u, scale(n, slope[0])));
    let side = scale(cross(up, along), palm.flip);

    let mut asset = Arc::into_inner(head.asset).expect("no one else has this person yet");
    let first = asset.base.len() as u32;
    for p in &solid.points {
        let p = p.map(|x| x / size);
        asset.base.push(add(middle, add(scale(along, p[0]), add(scale(side, p[1]), scale(up, p[2])))));
        asset.region.push(region::METAL);
        asset.paint.push([0.0, 1.0]);
        asset.skin_indices.push([palm.wrist as u32, 0, 0, 0, 0, 0, 0, 0]);
        asset.skin_weights.push([1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]);
        if !asset.worn.is_empty() {
            asset.worn.push([0.0; 3]);
        }
    }
    asset.faces.extend(solid.faces.iter().map(|[a, b, c]| {
        let [b, c] = if palm.flip < 0.0 { [c, b] } else { [b, c] };
        [first + a, first + b, first + c]
    }));
    asset.holds.insert(hand.into(), thing.into());
    Ok(asset)
}
