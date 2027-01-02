//! The deformable head: identity, expression, pose correctives and skinning.
use std::sync::Arc;

use crate::{
    Error,
    asset::Asset,
    body::Pose,
    cloth,
    control::Scene,
    math::{Q, V3, Xf, add, cos, cross, norm, qmul, scale, sin, sub},
    muscles::SHAPES,
    prop,
};

#[derive(Clone, Default, Debug, PartialEq)]
pub struct Geometry {
    pub positions: Vec<V3>,
    pub normals: Vec<V3>,
    /// Moves a point from the neutral head to the posed head.
    pub head: Xf,
}

pub struct Head {
    pub asset: Arc<Asset>,
    /// Neutral face for this identity, before expression and pose.
    pub neutral: Vec<V3>,
    pub neutral_normals: Vec<V3>,
    pub eye_centers: [V3; 2],
}

fn euler_xyz(r: V3) -> Q {
    let (cx, sx) = (cos(r[0] * 0.5), sin(r[0] * 0.5));
    let (cy, sy) = (cos(r[1] * 0.5), sin(r[1] * 0.5));
    let (cz, sz) = (cos(r[2] * 0.5), sin(r[2] * 0.5));
    [
        sx * cy * cz - cx * sy * sz,
        cx * sy * cz + sx * cy * sz,
        cx * cy * sz - sx * sy * cz,
        cx * cy * cz + sx * sy * sz,
    ]
}

/// First two columns of the rotation matrix, minus the identity: MHR's corrective input.
fn features(r: V3) -> [f32; 6] {
    let (cx, sx, cy, sy, cz, sz) = (cos(r[0]), sin(r[0]), cos(r[1]), sin(r[1]), cos(r[2]), sin(r[2]));
    [cy * cz - 1.0, cy * sz, -sy, -cx * sz + sx * sy * cz, cx * cz + sx * sy * sz - 1.0, sx * cy]
}

pub fn vertex_normals(positions: &[V3], faces: &[[u32; 3]], out: &mut Vec<V3>) {
    out.clear();
    out.resize(positions.len(), [0.0; 3]);
    for f in faces {
        let [a, b, c] = f.map(|i| positions[i as usize]);
        let n = cross(sub(b, a), sub(c, a));
        for i in f {
            out[*i as usize] = add(out[*i as usize], n);
        }
    }
    for n in out {
        *n = norm(*n);
    }
}

impl Head {
    /// The person a scene asks for, with what they hold.
    pub fn cast(mut asset: Asset, scene: &Scene) -> Result<Head, Error> {
        scene.suits(&asset)?;
        if !scene.build.is_empty() {
            asset.grow(&scene.build)?;
        }
        let mut head = Head::new(Arc::new(asset), &scene.identity);
        for (hand, thing) in &scene.holds {
            head = Head::new(Arc::new(prop::hold(head, hand, thing)?), &scene.identity);
        }
        Ok(head)
    }

    /// `identity` may be shorter than MHR's 45 weights; missing ones are zero.
    pub fn new(asset: Arc<Asset>, identity: &[f32]) -> Head {
        let mut neutral = asset.base.clone();
        for (i, w) in identity.iter().take(asset.identity_count).enumerate() {
            asset.shapes.add(i, *w, &mut neutral);
        }
        // Clothes hang on the person who wears them.
        let fitted = (!asset.worn.is_empty() && neutral != asset.base).then(|| cloth::worn(&asset, &neutral));
        for (p, off) in neutral.iter_mut().zip(fitted.as_ref().unwrap_or(&asset.worn)) {
            *p = add(*p, *off);
        }
        let mut neutral_normals = vec![];
        vertex_normals(&neutral, &asset.faces, &mut neutral_normals);
        let mut eye_centers = asset.eye_centers;
        for (c, region) in
            eye_centers.iter_mut().zip([crate::asset::region::EYE_L, crate::asset::region::EYE_R])
        {
            // Eyeballs move rigidly with identity, so any of their vertices gives the offset.
            if let Some(v) = asset.region.iter().position(|r| *r == region) {
                *c = add(*c, sub(neutral[v], asset.base[v]));
            }
        }
        Head { asset, neutral, neutral_normals, eye_centers }
    }

    /// Translation, rotation and scale of every joint in its parent.
    pub(crate) fn params(&self, pose: &Pose) -> Vec<[f32; 7]> {
        let mut params = self.asset.rest.clone();
        for l in &self.asset.links {
            params[l.joint][l.channel] += l.value * pose.angles[l.angle];
        }
        params
    }

    /// How each joint carries what is fixed to it from the bind pose.
    pub(crate) fn carry(&self, params: &[[f32; 7]], pose: &Pose) -> Vec<Xf> {
        let a = &*self.asset;
        let mut world: Vec<Xf> = Vec::with_capacity(a.joints.len());
        for (j, p) in a.joints.iter().zip(params) {
            let local = Xf {
                t: add(j.offset, [p[0], p[1], p[2]]),
                q: qmul(j.prerotation, euler_xyz([p[3], p[4], p[5]])),
                s: libm::exp2f(p[6]),
            };
            world.push(match j.parent {
                Some(i) => world[i].then(local),
                None => pose.place.map_or(local, |p| p.then(local)),
            });
        }
        world.iter().zip(a.inverse_bind.as_chunks::<8>().0).map(|(w, b)| w.then(Xf::from_slice(b))).collect()
    }

    pub fn evaluate(&self, expression: &[f32; SHAPES], pose: &Pose, out: &mut Geometry) {
        let a = &*self.asset;
        let params = self.params(pose);
        let mut rest = self.neutral.clone();
        for (i, w) in expression.iter().enumerate() {
            a.shapes.add(a.identity_count + i, *w, &mut rest);
        }
        if let Some(body) = &a.body {
            body.breath.add(0, pose.breath, &mut rest);
        }
        if pose.angles.iter().any(|p| *p != 0.0) {
            let f: Vec<[f32; 6]> = params[2..].iter().map(|p| features([p[3], p[4], p[5]])).collect();
            let mut hidden = vec![0.0f32; a.correctives.len()];
            for (row, input, w) in &a.corrective_net {
                hidden[*row as usize] += w * f[*input as usize / 6][*input as usize % 6];
            }
            for (i, h) in hidden.iter().enumerate() {
                a.correctives.add(i, h.max(0.0), &mut rest);
            }
        }

        let skin = self.carry(&params, pose);
        out.positions.clear();
        out.positions.extend(rest.iter().zip(&a.skin_indices).zip(&a.skin_weights).map(|((p, idx), wts)| {
            let mut v = [0.0; 3];
            for (i, w) in idx.iter().zip(wts) {
                if *w > 0.0 {
                    v = add(v, scale(skin[*i as usize].apply(*p), *w));
                }
            }
            v
        }));
        vertex_normals(&out.positions, &a.faces, &mut out.normals);
        out.head = skin[a.head_joint];
    }
}
