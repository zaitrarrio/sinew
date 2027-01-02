//! How a person's bones differ from the average person's (ADR-012).
use std::collections::BTreeMap;

use crate::{Error, asset::Bundle, err};

/// Part to how much longer or wider it is than the average person's, in cm, as a scene writes it.
pub type Build = BTreeMap<String, f32>;

/// The parts, with the least and the most that each may change.
pub const PARTS: [(&str, f32, f32); 9] = [
    ("shoulders", -8.0, 10.0),
    ("hips", -4.0, 5.0),
    ("torso", -12.0, 12.0),
    ("neck", -3.0, 4.0),
    ("upper_arms", -7.0, 8.0),
    ("forearms", -7.0, 8.0),
    ("thighs", -12.0, 14.0),
    ("shins", -12.0, 14.0),
    ("hands", -4.0, 4.0),
];

pub(crate) fn check(build: &Build) -> Result<(), Error> {
    for (name, v) in build {
        let Some((_, least, most)) = PARTS.iter().find(|(n, ..)| n == name) else {
            let all = PARTS.map(|(n, ..)| n).join(", ");
            return err(format!("build: there is no `{name}`; a build has {all}"));
        };
        if !(*least..=*most).contains(v) {
            return err(format!("build: {name} takes {least} to {most} cm, not {v}"));
        }
    }
    Ok(())
}

/// How far up the middle of the face moves.
pub(crate) fn rise(build: &Build) -> f32 {
    ["thighs", "shins", "torso", "neck"].iter().filter_map(|n| build.get(*n)).sum()
}

/// What a centimetre of each part does to MHR's joints.
pub(crate) struct Growth {
    parts: Vec<String>,
    /// (joint, channel, part, change per cm)
    links: Vec<(usize, usize, usize, f32)>,
}

impl Growth {
    pub(crate) fn read(b: &Bundle, joints: usize) -> Result<Growth, Error> {
        let parts: Vec<String> = serde_json::from_value(b.meta["build"].clone())
            .map_err(|_| Error("the body asset has no builds; rebuild it with `task asset`".into()))?;
        let (at, part, value) = (b.u32("build_joint")?, b.u32("build_index")?, b.f32("build_value")?);
        let links: Vec<_> = at
            .iter()
            .zip(part)
            .zip(value)
            .map(|((d, k), v)| (*d as usize / 7, *d as usize % 7, *k as usize, *v))
            .collect();
        if links.iter().any(|(j, c, k, _)| *j >= joints || (3..6).contains(c) || *k >= parts.len()) {
            return err("the body asset's builds are inconsistent; rebuild it with `task asset`");
        }
        Ok(Growth { parts, links })
    }

    /// Each joint's parameters at rest for this person: what is added to translations, and the scales.
    pub(crate) fn rest(&self, build: &Build, joints: usize) -> Vec<[f32; 7]> {
        let mut rest = vec![[0.0f32; 7]; joints];
        for (j, c, k, per_cm) in &self.links {
            let by = per_cm * build.get(&self.parts[*k]).copied().unwrap_or(0.0);
            // MHR scales by powers of two.
            rest[*j][*c] += if *c == 6 { libm::log2f(1.0 + by) } else { by };
        }
        rest
    }
}
