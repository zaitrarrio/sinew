//! The `.sinew` container and the typed head asset written by `tools/convert.py`.
use std::collections::BTreeMap;

use serde::Deserialize;

use crate::{
    Error,
    body::Rig,
    build::{Build, Growth},
    err,
    math::{V3, Xf, add},
    prop::Holds,
};

#[derive(Deserialize)]
struct ArrayInfo {
    #[serde(rename = "type")]
    kind: String,
    shape: Vec<usize>,
    offset: usize,
}

#[derive(Deserialize)]
struct Header {
    meta: serde_json::Value,
    arrays: BTreeMap<String, ArrayInfo>,
}

/// Named arrays read from a `.sinew` file.
pub struct Bundle {
    pub meta: serde_json::Value,
    floats: BTreeMap<String, Vec<f32>>,
    ints: BTreeMap<String, Vec<u32>>,
}

impl Bundle {
    pub fn parse(bytes: &[u8]) -> Result<Bundle, Error> {
        if bytes.len() < 12 || &bytes[..4] != b"SNEW" {
            return err("not a .sinew file");
        }
        let word = |i: usize| u32::from_le_bytes([bytes[i], bytes[i + 1], bytes[i + 2], bytes[i + 3]]);
        if word(4) != 1 {
            return err(format!("unsupported .sinew version {}", word(4)));
        }
        let Some((head, blob)) = bytes[12..].split_at_checked(word(8) as usize) else {
            return err("truncated .sinew header");
        };
        let header: Header =
            serde_json::from_slice(head).map_err(|e| Error(format!("bad .sinew header: {e}")))?;
        let mut out = Bundle { meta: header.meta, floats: BTreeMap::new(), ints: BTreeMap::new() };
        for (name, a) in header.arrays {
            let width = if a.kind.ends_with("16") { 2usize } else { 4 };
            let size = a.shape.iter().try_fold(width, |n, d| n.checked_mul(*d));
            let Some(raw) =
                size.and_then(|s| a.offset.checked_add(s)).and_then(|end| blob.get(a.offset..end))
            else {
                return err(format!("array {name} runs past the end of the file"));
            };
            let words = raw.as_chunks::<4>().0.iter().copied();
            let halves = raw.as_chunks::<2>().0.iter().copied();
            match a.kind.as_str() {
                "f32" => {
                    let v: Vec<f32> = words.map(f32::from_le_bytes).collect();
                    if v.iter().any(|x| !x.is_finite()) {
                        return err(format!("array {name} holds a non-finite number"));
                    }
                    out.floats.insert(name, v);
                }
                "u32" => {
                    out.ints.insert(name, words.map(u32::from_le_bytes).collect());
                }
                "i16" => {
                    out.floats.insert(name, halves.map(|h| f32::from(i16::from_le_bytes(h))).collect());
                }
                "u16" => {
                    out.ints.insert(name, halves.map(|h| u32::from(u16::from_le_bytes(h))).collect());
                }
                other => return err(format!("array {name} has unknown type {other}")),
            }
        }
        Ok(out)
    }
    pub fn f32(&self, name: &str) -> Result<&[f32], Error> {
        self.floats.get(name).map(Vec::as_slice).ok_or_else(|| Error(format!("missing array {name}")))
    }
    pub fn u32(&self, name: &str) -> Result<&[u32], Error> {
        self.ints.get(name).map(Vec::as_slice).ok_or_else(|| Error(format!("missing array {name}")))
    }
    fn vec3(&self, name: &str) -> Result<Vec<[f32; 3]>, Error> {
        Ok(self.f32(name)?.as_chunks::<3>().0.to_vec())
    }
}

/// Per-vertex offsets for a set of shapes, storing only vertices that move.
#[derive(Clone, Debug)]
pub struct SparseShapes {
    offsets: Vec<u32>,
    indices: Vec<u32>,
    values: Vec<[f32; 3]>,
}
impl SparseShapes {
    fn read(b: &Bundle, prefix: &str, vertices: usize) -> Result<Self, Error> {
        let mut s = SparseShapes {
            offsets: b.u32(&format!("{prefix}_offsets"))?.to_vec(),
            indices: b.u32(&format!("{prefix}_indices"))?.to_vec(),
            values: b.vec3(&format!("{prefix}_values"))?,
        };
        let units = match b.floats.get(&format!("{prefix}_unit")) {
            Some(u) if u.len() + 1 == s.offsets.len() => u.as_slice(),
            Some(_) => return err(format!("{prefix} shapes need one unit each")),
            None => &[],
        };
        let ordered = s.offsets.windows(2).all(|w| w[0] <= w[1]);
        let ends = s.offsets.last().is_some_and(|e| *e as usize == s.indices.len());
        if !ordered
            || !ends
            || s.indices.len() != s.values.len()
            || s.indices.iter().any(|i| *i as usize >= vertices)
        {
            return err(format!("{prefix} shapes are inconsistent"));
        }
        // Offsets kept as 16-bit integers count in their own shape's unit.
        for (range, unit) in s.offsets.windows(2).zip(units) {
            for v in &mut s.values[range[0] as usize..range[1] as usize] {
                *v = v.map(|x| x * unit);
            }
        }
        Ok(s)
    }
    pub fn len(&self) -> usize {
        self.offsets.len() - 1
    }
    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }
    pub fn add(&self, shape: usize, weight: f32, out: &mut [[f32; 3]]) {
        if weight == 0.0 {
            return;
        }
        let r = self.offsets[shape] as usize..self.offsets[shape + 1] as usize;
        for (i, v) in self.indices[r.clone()].iter().zip(&self.values[r]) {
            let o = &mut out[*i as usize];
            for k in 0..3 {
                o[k] += weight * v[k];
            }
        }
    }
    /// Offset of one vertex in one shape.
    pub fn at(&self, shape: usize, vertex: u32) -> [f32; 3] {
        let r = self.offsets[shape] as usize..self.offsets[shape + 1] as usize;
        match self.indices[r.clone()].binary_search(&vertex) {
            Ok(i) => self.values[r.start + i],
            Err(_) => [0.0; 3],
        }
    }
}

/// Surface kinds, matching `tools/convert.py` and `tools/dress.py`.
pub mod region {
    pub const SKIN: u32 = 0;
    pub const EYE_L: u32 = 1;
    pub const EYE_R: u32 = 2;
    pub const SWEATER: u32 = 7;
    pub const TROUSERS: u32 = 8;
    pub const SHOE: u32 = 9;
    pub const SOLE: u32 = 10;
    /// Not in any file: `prop` adds it when a hand holds something.
    pub const METAL: u32 = 11;
}

pub struct Joint {
    pub parent: Option<usize>,
    pub offset: [f32; 3],
    pub prerotation: [f32; 4],
}

/// One entry of the map from pose angles to joint parameters.
pub struct ParamLink {
    pub joint: usize,
    pub channel: usize,
    pub angle: usize,
    pub value: f32,
}

pub struct Asset {
    pub expressions: Vec<String>,
    pub identity_count: usize,
    /// Vertices before this index are MHR's own skin; the rest are cloth, shoes, eyes, teeth and mouth.
    pub mhr_vertices: usize,
    pub head_joint: usize,
    pub base: Vec<[f32; 3]>,
    pub faces: Vec<[u32; 3]>,
    pub region: Vec<u32>,
    /// Lip mask (on cloth, distance from its edge in cm) and ambient occlusion.
    pub paint: Vec<[f32; 2]>,
    pub skin_indices: Vec<[u32; 8]>,
    pub skin_weights: Vec<[f32; 8]>,
    pub shapes: SparseShapes,
    pub correctives: SparseShapes,
    /// (component, input feature, weight)
    pub corrective_net: Vec<(u32, u32, f32)>,
    pub joints: Vec<Joint>,
    pub inverse_bind: Vec<f32>,
    pub links: Vec<ParamLink>,
    pub eye_centers: [[f32; 3]; 2],
    pub lid_rims: [Vec<u32>; 2],
    /// Names of the angles that `links` refer to.
    pub pose_names: Vec<String>,
    /// How far each vertex of cloth stands off the skin it follows. Empty for the head.
    pub worn: Vec<V3>,
    pub body: Option<Figure>,
    /// What `prop` put in the hands.
    pub holds: Holds,
    /// How this person's bones differ from the average person's.
    pub build: Build,
    /// What that adds to each joint's parameters: translation in cm, rotation, and scale as a power of two.
    pub(crate) rest: Vec<[f32; 7]>,
}

/// What the whole-body asset has and the head does not.
pub struct Figure {
    pub rig: Rig,
    /// Height of the floor: the underside of the shoes in the bind pose.
    pub floor: f32,
    /// One shape: a full breath.
    pub breath: SparseShapes,
    /// One shape: the part of `worn` that is the cloth's own weight.
    pub(crate) hung: SparseShapes,
    growth: Growth,
    /// MHR's names for the joints that matter here.
    pub joints: BTreeMap<String, usize>,
}

impl Asset {
    pub fn parse(bytes: &[u8]) -> Result<Asset, Error> {
        let b = Bundle::parse(bytes)?;
        let number = |k: &str| {
            b.meta[k].as_u64().map(|v| v as usize).ok_or_else(|| Error(format!("missing metadata {k}")))
        };
        let expressions: Vec<String> = serde_json::from_value(b.meta["expressions"].clone())
            .map_err(|e| Error(format!("bad expression names: {e}")))?;
        let base = b.vec3("base")?;
        let n = base.len();
        let faces = b.u32("faces")?.as_chunks::<3>().0.to_vec();
        let parents = b.u32("joint_parents")?;
        let (offsets, prerot) = (b.vec3("joint_offsets")?, b.f32("joint_prerot")?.as_chunks::<4>().0);
        let joints: Vec<Joint> = parents
            .iter()
            .zip(&offsets)
            .zip(prerot)
            .map(|((p, o), q)| Joint {
                parent: (*p != u32::MAX).then_some(*p as usize),
                offset: *o,
                prerotation: *q,
            })
            .collect();
        let j = joints.len();
        let links: Vec<ParamLink> = b
            .u32("param_joint")?
            .iter()
            .zip(b.u32("param_index")?)
            .zip(b.f32("param_value")?)
            .map(|((d, a), v)| ParamLink {
                joint: *d as usize / 7,
                channel: *d as usize % 7,
                angle: *a as usize,
                value: *v,
            })
            .collect();
        let corrective_net: Vec<(u32, u32, f32)> = b
            .u32("corr_rows")?
            .iter()
            .zip(b.u32("corr_inputs")?)
            .zip(b.f32("corr_weights")?)
            .map(|((r, i), w)| (*r, *i, *w))
            .collect();
        let mut a = Asset {
            pose_names: serde_json::from_value(b.meta["pose"].clone())
                .map_err(|e| Error(format!("bad pose names: {e}")))?,
            worn: if b.floats.contains_key("worn") { b.vec3("worn")? } else { vec![] },
            body: None,
            holds: Holds::new(),
            build: Build::new(),
            rest: vec![[0.0; 7]; j],
            identity_count: number("identity_count")?,
            mhr_vertices: number("mhr_vertices")?,
            head_joint: number("head_joint")?,
            region: b.u32("region")?.to_vec(),
            paint: b.f32("paint")?.as_chunks::<2>().0.to_vec(),
            skin_indices: b.u32("skin_indices")?.as_chunks::<8>().0.to_vec(),
            skin_weights: b.f32("skin_weights")?.as_chunks::<8>().0.to_vec(),
            shapes: SparseShapes::read(&b, "shape", n)?,
            correctives: SparseShapes::read(&b, "corr", n)?,
            corrective_net,
            joints,
            inverse_bind: b.f32("inverse_bind")?.to_vec(),
            links,
            eye_centers: b.vec3("eye_centers")?.try_into().map_err(|_| Error("expected two eyes".into()))?,
            lid_rims: [b.u32("lid_rim_l")?.to_vec(), b.u32("lid_rim_r")?.to_vec()],
            expressions,
            base,
            faces,
        };
        let ok = a.region.len() == n
            && a.paint.len() == n
            && a.skin_indices.len() == n
            && a.skin_weights.len() == n
            && a.mhr_vertices <= n
            && a.head_joint < j
            && a.inverse_bind.len() == j * 8
            && a.expressions.len() == crate::muscles::SHAPES
            && a.shapes.len() == a.identity_count + a.expressions.len()
            && a.faces.iter().flatten().chain(a.lid_rims.iter().flatten()).all(|i| (*i as usize) < n)
            && a.skin_indices.iter().flatten().all(|i| (*i as usize) < j)
            && a.joints.iter().enumerate().all(|(i, x)| x.parent.is_none_or(|p| p < i))
            && a.links.iter().all(|l| l.joint < j && l.angle < a.pose_names.len())
            && a.pose_names.len() >= 6
            && (a.worn.is_empty() || a.worn.len() == n)
            && a.corrective_net
                .iter()
                .all(|c| (c.0 as usize) < a.correctives.len() && (c.1 as usize) < (j - 2) * 6);
        if !ok {
            return err("asset is inconsistent; rebuild it with `task asset`");
        }
        if let Some(floor) = b.meta["floor"].as_f64() {
            let joints: BTreeMap<String, usize> = serde_json::from_value(b.meta["joints"].clone())
                .map_err(|e| Error(format!("bad joint names: {e}")))?;
            let [breath, hung] = ["breath", "hung"].map(|name| SparseShapes::read(&b, name, n));
            let (breath, hung) = (breath?, hung?);
            if breath.len() != 1 || hung.len() != 1 {
                return err(
                    "the body asset needs exactly one breath and one way to hang; rebuild it with `task asset`",
                );
            }
            let growth = Growth::read(&b, j)?;
            a.body = Some(Figure {
                rig: Rig::new(&a, &joints)?,
                floor: floor as f32,
                breath,
                hung,
                growth,
                joints,
            });
        }
        Ok(a)
    }

    /// Give the person these bones. Everything that is fixed to them follows.
    pub(crate) fn grow(&mut self, build: &Build) -> Result<(), Error> {
        let Some(figure) = &self.body else {
            return err("build needs the whole-body asset");
        };
        self.rest = figure.growth.rest(build, self.joints.len());
        let rig = Rig::new(self, &figure.joints)?;
        self.build = build.clone();
        self.body.as_mut().expect("it was there a moment ago").rig = rig;
        Ok(())
    }

    /// Joint transforms in the pose that the mesh was made in, which is the average person's.
    pub(crate) fn bind(&self) -> Vec<Xf> {
        self.stand(|_| [0.0; 7])
    }

    /// Joint transforms in the same pose with this person's bones.
    pub fn built(&self) -> Vec<Xf> {
        self.stand(|j| self.rest[j])
    }

    fn stand(&self, rest: impl Fn(usize) -> [f32; 7]) -> Vec<Xf> {
        let mut world: Vec<Xf> = Vec::with_capacity(self.joints.len());
        for (i, j) in self.joints.iter().enumerate() {
            let [x, y, z, .., size] = rest(i);
            let local = Xf { t: add(j.offset, [x, y, z]), q: j.prerotation, s: libm::exp2f(size) };
            world.push(j.parent.map_or(local, |p| world[p].then(local)));
        }
        world
    }

    pub fn expression(&self, name: &str) -> Option<usize> {
        self.expressions.iter().position(|e| e == name)
    }
}
