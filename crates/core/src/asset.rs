//! The `.sinew` container and the typed head asset written by `tools/convert.py`.
use std::collections::BTreeMap;

use serde::Deserialize;

use crate::{Error, err};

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
            let size = a.shape.iter().try_fold(4usize, |n, d| n.checked_mul(*d));
            let Some(raw) =
                size.and_then(|s| a.offset.checked_add(s)).and_then(|end| blob.get(a.offset..end))
            else {
                return err(format!("array {name} runs past the end of the file"));
            };
            let words = raw.as_chunks::<4>().0.iter().copied();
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
        let s = SparseShapes {
            offsets: b.u32(&format!("{prefix}_offsets"))?.to_vec(),
            indices: b.u32(&format!("{prefix}_indices"))?.to_vec(),
            values: b.vec3(&format!("{prefix}_values"))?,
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

/// Surface kinds, matching `tools/convert.py`.
pub mod region {
    pub const SKIN: u32 = 0;
    pub const EYE_L: u32 = 1;
    pub const EYE_R: u32 = 2;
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
    /// Vertices before this index are MHR's own; the rest are eyes, teeth and mouth.
    pub mhr_vertices: usize,
    pub head_joint: usize,
    pub base: Vec<[f32; 3]>,
    pub faces: Vec<[u32; 3]>,
    pub region: Vec<u32>,
    /// Lip mask and ambient occlusion.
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
        let a = Asset {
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
            && a.links.iter().all(|l| l.joint < j && l.angle < 6)
            && a.corrective_net
                .iter()
                .all(|c| (c.0 as usize) < a.correctives.len() && (c.1 as usize) < (j - 2) * 6);
        if ok { Ok(a) } else { err("head asset is inconsistent; rebuild it with `task asset`") }
    }

    pub fn expression(&self, name: &str) -> Option<usize> {
        self.expressions.iter().position(|e| e == name)
    }
}
