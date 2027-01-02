//! How the sweater hangs on this person (ADR-012): `drape` of `tools/dress.py`, for shapes other than the average.
use std::collections::HashMap;

use crate::{
    asset::{Asset, region},
    math::{V3, add, atan2, len, scale, smoothstep, sub},
};

/// How far off the skin a turned-in edge ends, as a share of the edge itself.
const TURNED: f32 = 0.45;
/// How much a hanging fold falls back toward the body, per cm of height.
const FALL: f32 = 0.10;
const ROUNDS: usize = 12;

/// What each vertex of cloth adds to the skin under it, for a person with this skin in the bind pose.
pub(crate) fn worn(asset: &Asset, skin: &[V3]) -> Vec<V3> {
    let mut worn = asset.worn.clone();
    let Some(body) = &asset.body else {
        return worn;
    };
    // Take off what hangs on the average person, and hang it again.
    body.hung.add(0, -1.0, &mut worn);
    let eased: Vec<V3> = skin.iter().zip(&worn).map(|(p, o)| add(*p, *o)).collect();
    for (i, by) in hang(asset, &eased) {
        worn[i] = add(worn[i], by);
    }
    worn
}

/// What its weight adds to each vertex of the sweater.
pub(crate) fn hang(asset: &Asset, cloth: &[V3]) -> Vec<(usize, V3)> {
    // An edge is turned in, and that second row sits on the same skin as the first.
    let (mut seen, mut outer, mut turned) = (HashMap::new(), vec![], vec![]);
    for i in (0..asset.base.len()).filter(|i| asset.region[*i] == region::SWEATER) {
        match seen.entry(asset.base[i].map(f32::to_bits)) {
            std::collections::hash_map::Entry::Occupied(of) => turned.push((i, *of.get())),
            std::collections::hash_map::Entry::Vacant(new) => {
                new.insert(outer.len());
                outer.push(i);
            }
        }
    }

    // Around the trunk, each point lies as far out as the cloth above it lets it fall.
    struct Around {
        y: f32,
        turn: f32,
        out: V3,
        r: f32,
    }
    let around: Vec<Around> = (outer.iter())
        .map(|i| {
            let [x, y, z] = cloth[*i];
            let (flat, r) = ([x, 0.0, z + 1.5], len([x, 0.0, z + 1.5]));
            Around { y, turn: atan2(x, z + 1.5), out: scale(flat, 1.0 / r), r }
        })
        .collect();
    let above: Vec<&Around> = (around.iter().zip(&outer))
        .filter(|(a, i)| a.y < 137.0 && cloth[**i][0].abs() < 19.0)
        .map(|(a, _)| a)
        .collect();
    let mut move_by: Vec<V3> = (around.iter().zip(&outer))
        .map(|(a, i)| {
            let on =
                (1.0 - smoothstep(17.0, 23.0, cloth[*i][0].abs())) * (1.0 - smoothstep(130.0, 137.0, a.y));
            if on == 0.0 {
                return [0.0; 3];
            }
            let fall = above.iter().filter(|b| b.y > a.y).fold(0.0f32, |most, b| {
                let wide = (b.turn - a.turn).abs();
                let wide = wide.min(std::f32::consts::TAU - wide);
                most.max(b.r - FALL * (b.y - a.y) - 20.0 * wide * wide)
            });
            scale(a.out, (fall - a.r).clamp(0.0, 6.0) * on)
        })
        .collect();

    // Smooth it along the cloth.
    let mut near = vec![vec![]; outer.len()];
    let index: HashMap<u32, usize> = outer.iter().enumerate().map(|(k, i)| (*i as u32, k)).collect();
    for f in &asset.faces {
        if let [Some(a), Some(b), Some(c)] = f.map(|i| index.get(&i).copied()) {
            for (from, to) in [(a, b), (b, c), (c, a)] {
                near[from].push(to);
                near[to].push(from);
            }
        }
    }
    for n in &mut near {
        n.sort_unstable();
        n.dedup();
    }
    for _ in 0..ROUNDS {
        move_by = (move_by.iter().zip(&near))
            .map(|(p, n)| {
                let sum = n.iter().fold([0.0; 3], |s, k| add(s, move_by[*k]));
                let middle = scale(sum, 1.0 / n.len().max(1) as f32);
                add(*p, scale(sub(middle, *p), 0.5))
            })
            .collect();
    }
    let edges = turned.iter().map(|(i, of)| (*i, scale(move_by[*of], TURNED)));
    outer.iter().copied().zip(move_by.iter().copied()).chain(edges).collect()
}
