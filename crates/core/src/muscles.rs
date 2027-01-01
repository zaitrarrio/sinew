//! Named facial muscles and their effect on MHR's expression shapes (ADR-002).
use crate::{Error, err, math::exp};

/// Number of MHR expression shapes.
pub const SHAPES: usize = 72;

/// In shape names, `*` is the muscle's own side and `^` the direction away from it.
type Pull = &'static [(&'static str, f32)];

const PAIRED: &[(&str, Pull)] = &[
    ("frontalis_medial", &[("innerBrowRaiser_*", 1.0)]),
    ("frontalis_lateral", &[("outerBrowRaiser_*", 1.0)]),
    ("corrugator", &[("browLowerer_*", 1.0)]),
    ("orbicularis_oculi_palpebral", &[("eyesClosed_*", 1.0), ("lidTightener_*", 0.35)]),
    ("orbicularis_oculi_orbital", &[("cheekRaiser_*", 1.0), ("lidTightener_*", 0.4)]),
    ("levator_palpebrae", &[("upperLidRaiser_*", 1.0)]),
    ("levator_labii", &[("upperLipRaiser_*", 1.0), ("nasolabialFurrow_*", 0.3)]),
    (
        "levator_labii_alaeque_nasi",
        &[("noseWrinkler_*", 1.0), ("upperLipRaiser_*", 0.35), ("nostrilDilator_*", 0.2)],
    ),
    (
        "zygomaticus_major",
        &[("lipCornerPuller_*", 1.0), ("cheekRaiser_*", 0.2), ("nasolabialFurrow_*", 0.15)],
    ),
    ("zygomaticus_minor", &[("nasolabialFurrow_*", 0.8), ("upperLipRaiser_*", 0.35)]),
    ("levator_anguli_oris", &[("lipCornerPuller_*", 0.45), ("dimpler_*", 0.3)]),
    ("buccinator", &[("dimpler_*", 1.0), ("cheekSuck_*", 0.3)]),
    ("risorius", &[("lipStretcher_*", 0.8), ("dimpler_*", 0.2)]),
    ("platysma", &[("lipStretcher_*", 0.7), ("lowerLipDepressor_*", 0.35), ("lipCornerDepressor_*", 0.3)]),
    ("depressor_anguli_oris", &[("lipCornerDepressor_*", 1.0)]),
    ("depressor_labii", &[("lowerLipDepressor_*", 1.0)]),
    ("orbicularis_oris_marginal", &[("lipTightener_*", 0.8), ("lipPressor_*", 0.6)]),
    ("orbicularis_oris_peripheral", &[("lipPucker_*", 1.0)]),
    ("orbicularis_oris_inner", &[("lipSuck_*B", 1.0), ("lipSuck_*T", 1.0)]),
    ("orbicularis_oris_closing", &[("lipsToward_*B", 1.0), ("lipsToward_*T", 1.0)]),
    ("incisivus", &[("lipFunneler_*B", 1.0), ("lipFunneler_*T", 1.0)]),
    ("lateral_pterygoid", &[("jawThrust", 0.5), ("jawSideways^", 0.7)]),
    ("nasalis_transverse", &[("nostrilCompressor_*", 1.0)]),
    ("nasalis_alar", &[("nostrilDilator_*", 1.0)]),
];

const MIDLINE: &[(&str, Pull)] = &[
    (
        "procerus",
        &[("browLowerer_L", 0.5), ("browLowerer_R", 0.5), ("noseWrinkler_L", 0.15), ("noseWrinkler_R", 0.15)],
    ),
    ("mentalis", &[("chinRaiser_B", 1.0), ("chinRaiser_T", 0.7)]),
    ("digastric", &[("jawDrop", 1.0)]),
    ("masseter", &[("jawDrop", -1.0)]),
];

/// Total muscles, counting left and right separately.
pub const COUNT: usize = PAIRED.len() * 2 + MIDLINE.len();

/// Muscle names in activation order: `name_L`, `name_R`, ..., then midline muscles.
pub fn names() -> impl Iterator<Item = String> {
    PAIRED
        .iter()
        .flat_map(|(n, _)| [format!("{n}_L"), format!("{n}_R")])
        .chain(MIDLINE.iter().map(|(n, _)| n.to_string()))
}

pub fn index(name: &str) -> Option<usize> {
    names().position(|n| n == name)
}

/// Muscle slots for a control name. A paired muscle without a suffix means both sides.
pub fn resolve(name: &str) -> Result<Vec<usize>, Error> {
    if let Some(i) = index(name) {
        return Ok(vec![i]);
    }
    if let (Some(l), Some(r)) = (index(&format!("{name}_L")), index(&format!("{name}_R"))) {
        return Ok(vec![l, r]);
    }
    let stem = name.trim_end_matches("_L").trim_end_matches("_R");
    let mut near: Vec<String> = names()
        .map(|n| n.trim_end_matches("_L").trim_end_matches("_R").to_string())
        .filter(|n| n.contains(stem) || stem.contains(n.as_str()))
        .collect();
    near.dedup();
    if near.is_empty() {
        near = PAIRED.iter().chain(MIDLINE).map(|(n, _)| n.to_string()).collect();
    }
    err(format!("unknown muscle `{name}`; try {}", near.join(", ")))
}

/// Contraction of every muscle, 0 to 1.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Activations(pub [f32; COUNT]);
impl Default for Activations {
    fn default() -> Self {
        Activations([0.0; COUNT])
    }
}
impl Activations {
    pub fn set(&mut self, name: &str, value: f32) -> Result<(), Error> {
        for i in resolve(name)? {
            self.0[i] = value.clamp(0.0, 1.0);
        }
        Ok(())
    }
}

/// First-order activation dynamics: 15 ms rise, 50 ms fall.
pub fn activate(current: f32, target: f32, dt: f32) -> f32 {
    let tau = if target > current { 0.015 } else { 0.050 };
    target + (current - target) * exp(-dt / tau)
}

/// The compiled muscle-to-shape table for one asset's shape order.
#[derive(Clone)]
pub struct Map {
    links: Vec<(usize, usize, f32)>,
    lids: [(usize, usize); 2],
    jaw: usize,
    /// Shapes that bring the lips together over an open jaw.
    closing: [usize; 4],
}

impl Map {
    pub fn new(expressions: &[String]) -> Map {
        let find = |n: &str| {
            expressions
                .iter()
                .position(|e| e == n)
                .unwrap_or_else(|| panic!("MHR has no expression shape {n}"))
        };
        let mut links = vec![];
        for (m, (_, pulls)) in PAIRED.iter().enumerate() {
            for (side, letter, away) in [(0, "L", "Right"), (1, "R", "Left")] {
                for (shape, gain) in *pulls {
                    let shape = shape.replace('*', letter).replace('^', away);
                    links.push((m * 2 + side, find(&shape), *gain));
                }
            }
        }
        for (m, (_, pulls)) in MIDLINE.iter().enumerate() {
            links.extend(pulls.iter().map(|(shape, gain)| (PAIRED.len() * 2 + m, find(shape), *gain)));
        }
        let lids =
            ["L", "R"].map(|s| (find(&format!("upperLidRaiser_{s}")), find(&format!("eyesClosed_{s}"))));
        let closing = ["LB", "LT", "RB", "RT"].map(|q| find(&format!("lipsToward_{q}")));
        Map { links, lids, jaw: find("jawDrop"), closing }
    }

    pub fn weights(&self, a: &Activations) -> [f32; SHAPES] {
        let mut w = [0.0; SHAPES];
        for (muscle, shape, gain) in &self.links {
            w[*shape] += a.0[*muscle] * gain;
        }
        for x in &mut w {
            *x = x.clamp(0.0, 1.0);
        }
        for (raise, shut) in self.lids {
            w[raise] *= 1.0 - w[shut];
        }
        // These shapes undo the jaw's opening. Any further and the lower lip passes through the upper.
        for i in self.closing {
            w[i] = w[i].min(w[self.jaw]);
        }
        w
    }
}

/// One-off form of [`Map::weights`].
pub fn shape_weights(a: &Activations, expressions: &[String]) -> [f32; SHAPES] {
    Map::new(expressions).weights(a)
}
