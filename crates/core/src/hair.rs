//! Hair: procedural grooming and an elastic rod solver in physical units, CGS (ADR-003).
use std::f32::consts::TAU;

use serde::{Deserialize, Serialize};

use crate::{
    Error, err,
    head::{Geometry, Head},
    math::*,
    sim::{Frame, Profile},
};

/// Nodes along every guide and rendered strand.
pub const NODES: usize = 10;

#[derive(Clone, Copy, Debug)]
pub struct RodParams {
    /// Young's modulus, dyn/cm2.
    pub youngs: f32,
    /// Strand radius, cm.
    pub radius: f32,
    /// g/cm3
    pub density: f32,
}
impl RodParams {
    pub const HUMAN_HAIR: RodParams = RodParams { youngs: 3.9e10, radius: 0.004, density: 1.3 };
    /// Fraction of the true axial stiffness that is kept. Real hair barely stretches; this
    /// still holds stretch far below what is visible and keeps the linear system well scaled.
    const AXIAL: f64 = 0.02;
}

type D3 = [f64; 3];
type M3 = [[f64; 3]; 3];

fn wide(v: V3) -> D3 {
    v.map(f64::from)
}
fn minus(a: D3, b: D3) -> D3 {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}
fn mul(m: &M3, v: D3) -> D3 {
    m.map(|r| r[0] * v[0] + r[1] * v[1] + r[2] * v[2])
}
fn turn(q: Q) -> M3 {
    let c = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]].map(|e| wide(qrot(q, e)));
    std::array::from_fn(|r| std::array::from_fn(|k| c[k][r]))
}

const E3: V3 = [0.0, 0.0, 1.0];
/// Half-bandwidth of the system: a node couples to the two nodes on either side.
const BAND: usize = 8;

/// One inextensible elastic strand, clamped at its first segment.
///
/// Bending follows Bergou et al., "Discrete Elastic Rods" (2008): curvature is measured in
/// a twist-free frame carried from the root. Time stepping is implicit Euler with a direct
/// banded solve, so stiffness does not depend on iteration counts.
#[derive(Clone, Debug, PartialEq)]
pub struct Rod {
    x: Vec<V3>,
    v: Vec<V3>,
    root: Q,
    rest_len: Vec<f32>,
    /// Turn from each segment to the next, in the carried frame of the first.
    rest_turn: Vec<Q>,
    mass: Vec<f32>,
    /// Axial and bending stiffness, EA and EI.
    axial: f64,
    bending: f64,
}

/// Segment frames along a polyline, carried without twist from the given root frame.
fn carry(line: &[V3], root: Q) -> impl Iterator<Item = Q> {
    let (mut q, mut dir) = (root, qrot(root, E3));
    line.windows(2).map(move |p| {
        let d = norm(sub(p[1], p[0]));
        q = qnorm(qmul(qfrom_to(dir, d), q));
        dir = d;
        q
    })
}

/// Contact plane for a node: outward normal and penetration.
type Contact = Option<(V3, f32)>;

impl Rod {
    pub fn new(line: &[V3], p: RodParams) -> Rod {
        let area = std::f32::consts::PI * p.radius * p.radius;
        let rest_len: Vec<f32> = line.windows(2).map(|w| len(sub(w[1], w[0])).max(1e-3)).collect();
        let root = qfrom_to(E3, norm(sub(line[1], line[0])));
        let frames: Vec<Q> = carry(line, root).collect();
        let rest_turn = frames.windows(2).map(|f| qfrom_to(E3, qrot(qconj(f[0]), qrot(f[1], E3)))).collect();
        let mass = (0..line.len())
            .map(|i| {
                let before = if i > 0 { rest_len[i - 1] } else { 0.0 };
                let after = rest_len.get(i).copied().unwrap_or(0.0);
                0.5 * p.density * area * (before + after)
            })
            .collect();
        Rod {
            x: line.to_vec(),
            v: vec![[0.0; 3]; line.len()],
            root,
            rest_len,
            rest_turn,
            mass,
            axial: f64::from(p.youngs) * f64::from(area) * RodParams::AXIAL,
            bending: f64::from(p.youngs * area * p.radius * p.radius * 0.25),
        }
    }

    pub fn nodes(&self) -> &[V3] {
        &self.x
    }

    /// Advance by `h` seconds with the root clamped at `root`, pointing along `frame`.
    fn advance(&mut self, h: f32, root: V3, frame: Q, wind: V3, drag: f32, contact: impl Fn(V3) -> Contact) {
        let n = self.x.len();
        let free = n - 2;
        let start = self.x.clone();
        // Start the solve from last step's shape, carried rigidly by the root.
        let swing = qmul(frame, qconj(self.root));
        for i in 2..n {
            self.x[i] = add(root, qrot(swing, sub(start[i], start[0])));
        }
        self.root = frame;
        self.x[0] = root;
        self.x[1] = mad(root, qrot(frame, E3), self.rest_len[0]);
        let (h, drag) = (f64::from(h), f64::from(drag));
        let mut a = vec![[0.0f64; BAND + 1]; free * 3];
        let mut b = vec![0.0f64; free * 3];
        for _ in 0..NEWTON {
            a.fill([0.0; BAND + 1]);
            b.fill(0.0);
            let push = |b: &mut Vec<f64>, i: usize, f: D3| {
                if i >= 2 {
                    for k in 0..3 {
                        b[(i - 2) * 3 + k] += f[k];
                    }
                }
            };

            for i in 2..n {
                let m = f64::from(self.mass[i]);
                let (x, x0, v0, w) = (wide(self.x[i]), wide(start[i]), wide(self.v[i]), wide(wind));
                let f = std::array::from_fn(|k| {
                    let v = (x[k] - x0[k]) / h;
                    m * ((v0[k] - v) / h + f64::from(GRAVITY[k]) + drag * (w[k] - v))
                });
                push(&mut b, i, f);
                let d = m * (1.0 / (h * h) + drag / h);
                block(&mut a, i, i, |r, c| if r == c { d } else { 0.0 });
                if let Some((nrm, depth)) = contact(self.x[i]) {
                    let nrm = wide(nrm);
                    let k = CONTACT * d;
                    push(&mut b, i, nrm.map(|c| c * k * f64::from(depth)));
                    block(&mut a, i, i, |r, c| k * nrm[r] * nrm[c]);
                }
            }

            for i in 1..n - 1 {
                let l = f64::from(self.rest_len[i]);
                let e = minus(wide(self.x[i + 1]), wide(self.x[i]));
                let e_len = (e[0] * e[0] + e[1] * e[1] + e[2] * e[2]).sqrt().max(1e-9);
                let d = e.map(|c| c / e_len);
                let k = self.axial / l;
                let f = d.map(|c| c * k * (e_len - l));
                push(&mut b, i, f);
                push(&mut b, i + 1, f.map(|c| -c));
                let side = (1.0 - l / e_len).max(0.0);
                let m =
                    |r: usize, c: usize| k * (d[r] * d[c] * (1.0 - side) + if r == c { side } else { 0.0 });
                block(&mut a, i, i, m);
                block(&mut a, i + 1, i + 1, m);
                block(&mut a, i + 1, i, |r, c| -m(r, c));
            }

            // Bending at node i, between segments i-1 and i: energy k/2 |t_i - Q t_(i-1)|^2.
            for (i, frame) in (1..n - 1).zip(carry(&self.x, frame)) {
                let (l0, l1) = (f64::from(self.rest_len[i - 1]), f64::from(self.rest_len[i]));
                let q = turn(qmul(qmul(frame, self.rest_turn[i - 1]), qconj(frame)));
                let t0 = minus(wide(self.x[i]), wide(self.x[i - 1])).map(|c| c / l0);
                let t1 = minus(wide(self.x[i + 1]), wide(self.x[i])).map(|c| c / l1);
                let k = self.bending * 2.0 / (l0 + l1);
                let c = minus(t1, mul(&q, t0));
                // d(error)/d(node): J0 = Q/l0, J1 = -I/l1 - Q/l0, J2 = I/l1.
                let eye = |r: usize, c: usize| if r == c { 1.0 / l1 } else { 0.0 };
                let j: [M3; 3] = [
                    std::array::from_fn(|r| std::array::from_fn(|c| q[r][c] / l0)),
                    std::array::from_fn(|r| std::array::from_fn(|c| -eye(r, c) - q[r][c] / l0)),
                    std::array::from_fn(|r| std::array::from_fn(|c| eye(r, c))),
                ];
                for (u, ju) in j.iter().enumerate() {
                    push(
                        &mut b,
                        i + u - 1,
                        std::array::from_fn(|r| -k * (0..3).map(|s| ju[s][r] * c[s]).sum::<f64>()),
                    );
                    for (w, jw) in j.iter().enumerate().take(u + 1) {
                        block(&mut a, i + u - 1, i + w - 1, |r, c| {
                            k * (0..3).map(|s| ju[s][r] * jw[s][c]).sum::<f64>()
                        });
                    }
                }
            }

            solve_banded(&mut a, &mut b);
            for i in 2..n {
                for k in 0..3 {
                    self.x[i][k] += b[(i - 2) * 3 + k] as f32;
                }
            }
            if b.iter().all(|d| d.abs() < CONVERGED) {
                break;
            }
        }
        let h = h as f32;
        for i in 0..n {
            self.v[i] = scale(sub(self.x[i], start[i]), 1.0 / h);
        }
    }

    /// Advance a free-standing rod whose root stays where it is.
    pub fn substep(&mut self, h: f32, drag: f32) {
        self.advance(h, self.x[0], self.root, [0.0; 3], drag, |_| None);
    }

    fn worst_stretch(&self) -> f32 {
        self.x
            .windows(2)
            .zip(&self.rest_len)
            .map(|(w, l)| (len(sub(w[1], w[0])) / l - 1.0).abs())
            .fold(0.0, f32::max)
    }
}

const GRAVITY: V3 = [0.0, -981.0, 0.0];
/// Most Newton iterations per step; a strand stops early once no node moves by `CONVERGED` cm.
const NEWTON: usize = 3;
const CONVERGED: f64 = 1e-3;
/// Contact stiffness relative to a node's inertia over one step.
const CONTACT: f64 = 40.0;

/// Add a 3x3 block, keeping the lower triangle. Clamped nodes are not unknowns.
#[inline]
fn block(a: &mut [[f64; BAND + 1]], i: usize, j: usize, m: impl Fn(usize, usize) -> f64) {
    if i < 2 || j < 2 || i < j {
        return;
    }
    for r in 0..3 {
        for c in 0..3 {
            let (row, col) = ((i - 2) * 3 + r, (j - 2) * 3 + c);
            if row >= col {
                a[row][row - col] += m(r, c);
            }
        }
    }
}

/// Solve `A x = b` in place for a symmetric positive-definite band matrix.
/// `a[i][k]` holds `A[i][i - k]`; the solution replaces `b`.
fn solve_banded(a: &mut [[f64; BAND + 1]], b: &mut [f64]) {
    for i in 0..b.len() {
        for j in i.saturating_sub(BAND)..=i {
            let mut s = a[i][i - j];
            for k in i.saturating_sub(BAND)..j {
                if j - k <= BAND {
                    s -= a[i][i - k] * a[j][j - k];
                }
            }
            a[i][i - j] = if i == j { s.max(1e-30).sqrt() } else { s / a[j][0] };
        }
    }
    for i in 0..b.len() {
        for k in i.saturating_sub(BAND)..i {
            b[i] -= a[i][i - k] * b[k];
        }
        b[i] /= a[i][0];
    }
    for i in (0..b.len()).rev() {
        for k in i + 1..(i + BAND + 1).min(b.len()) {
            b[i] -= a[k][k - i] * b[k];
        }
        b[i] /= a[i][0];
    }
}

/// Gap kept between simulated hair and skin, cm.
const CLEARANCE: f32 = 0.12;
const GRID: usize = 40;

/// Signed distance to the upper head in its neutral pose.
#[derive(Clone)]
pub struct Skull {
    origin: V3,
    cell: V3,
    d: Vec<f32>,
}
impl Skull {
    fn new(head: &Head) -> Skull {
        let n = head.asset.mhr_vertices;
        // The face is far denser than the scalp, and hair rarely touches it: thin it out.
        let pts: Vec<(V3, V3)> = (0..n)
            .filter(|i| {
                let p = head.neutral[*i];
                p[1] > 152.0 && (p[2] < 7.0 || p[1] > 166.0 || i % 7 == 0)
            })
            .map(|i| (head.neutral[i], head.neutral_normals[i]))
            .collect();
        let (mut lo, mut hi) = ([f32::MAX; 3], [f32::MIN; 3]);
        for (p, _) in &pts {
            for k in 0..3 {
                lo[k] = lo[k].min(p[k] - 1.5);
                hi[k] = hi[k].max(p[k] + 1.5);
            }
        }
        let cell = scale(sub(hi, lo), 1.0 / (GRID - 1) as f32);
        let mut d = Vec::with_capacity(GRID * GRID * GRID);
        for z in 0..GRID {
            for y in 0..GRID {
                for x in 0..GRID {
                    let p =
                        [lo[0] + cell[0] * x as f32, lo[1] + cell[1] * y as f32, lo[2] + cell[2] * z as f32];
                    // Implicit moving least squares: a smooth surface through points and normals.
                    let (mut num, mut den) = (0.0f32, 0.0f32);
                    for (c, n) in &pts {
                        let e = sub(p, *c);
                        let r2 = dot(e, e) + 0.02;
                        let w = 1.0 / (r2 * r2 * r2);
                        num += w * dot(e, *n);
                        den += w;
                    }
                    d.push(num / den);
                }
            }
        }
        Skull { origin: lo, cell, d }
    }

    /// Distance and outward normal at a point in neutral-head space.
    fn sample(&self, p: V3) -> (f32, V3) {
        let mut base = [0usize; 3];
        let mut f = [0.0f32; 3];
        for k in 0..3 {
            let g = (p[k] - self.origin[k]) / self.cell[k];
            if !(g >= 0.0 && g < (GRID - 1) as f32) {
                return (f32::MAX, [0.0, 1.0, 0.0]);
            }
            base[k] = g as usize;
            f[k] = g - base[k] as f32;
        }
        let at =
            |x: usize, y: usize, z: usize| self.d[((base[2] + z) * GRID + base[1] + y) * GRID + base[0] + x];
        let mix = |a: f32, b: f32, t: f32| a + (b - a) * t;
        let (mut d, mut g) = (0.0, [0.0f32; 3]);
        let (mut zs, mut gx, mut gy) = ([0.0f32; 2], [0.0f32; 2], [0.0f32; 2]);
        for z in 0..2 {
            let (a, b, c, e) = (at(0, 0, z), at(1, 0, z), at(0, 1, z), at(1, 1, z));
            zs[z] = mix(mix(a, b, f[0]), mix(c, e, f[0]), f[1]);
            gx[z] = mix(b - a, e - c, f[1]);
            gy[z] = mix(c - a, e - b, f[0]);
        }
        d += mix(zs[0], zs[1], f[2]);
        g[0] = mix(gx[0], gx[1], f[2]) / self.cell[0];
        g[1] = mix(gy[0], gy[1], f[2]) / self.cell[1];
        g[2] = (zs[1] - zs[0]) / self.cell[2];
        (d, norm(g))
    }
}

/// Procedural hairstyle. Lengths are in cm.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct HairStyle {
    pub seed: u64,
    pub top: f32,
    pub sides: f32,
    /// 0 is straight, 1 is tightly curled.
    pub curl: f32,
    /// How strongly strands gather toward their guide at the tip, 0 to 1.
    pub clump: f32,
    /// Stray strands, 0 to 1.
    pub frizz: f32,
    /// Linear RGB.
    pub color: V3,
}
impl Default for HairStyle {
    fn default() -> Self {
        HairStyle {
            seed: 11,
            top: 5.2,
            sides: 2.1,
            curl: 0.18,
            clump: 0.55,
            frizz: 0.25,
            color: [0.050, 0.024, 0.012],
        }
    }
}
impl HairStyle {
    pub(crate) fn validate(&self) -> Result<(), Error> {
        let unit = [self.curl, self.clump, self.frizz, self.color[0], self.color[1], self.color[2]];
        if ![self.top, self.sides].iter().all(|l| (0.3..=30.0).contains(l)) {
            return err("hair lengths must be between 0.3 and 30 cm");
        }
        if !unit.iter().all(|x| (0.0..=1.0).contains(x)) {
            return err("hair curl, clump, frizz and color must be between 0 and 1");
        }
        Ok(())
    }
}

/// How a strand follows the head.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    /// Simulated: turns with the head and adds guide motion.
    Scalp,
    /// Brows and lashes: fixed to their triangle's moving frame.
    Fixed,
}

/// A rendered strand, rooted at a barycentric point on a triangle.
#[derive(Clone, Debug)]
pub struct Strand {
    pub kind: Kind,
    pub tri: [u32; 3],
    pub bary: V3,
    pub guides: [u32; 3],
    pub weights: V3,
    /// Offsets from the root: in neutral-head axes (`Scalp`) or triangle axes (`Fixed`).
    pub rest: [V3; NODES],
    /// Radius in cm at the root.
    pub width: f32,
    /// Random value for colour variation.
    pub tone: f32,
}

impl Strand {
    /// Lashes carry no colour variation, which is how the hair shader tells them from brows.
    pub fn is_lash(&self) -> bool {
        self.kind == Kind::Fixed && self.tone == 0.0
    }
}

struct Guide {
    tri: [u32; 3],
    bary: V3,
    rest: [V3; NODES],
    frame: Q,
}

/// A groomed head of hair and its guides.
pub struct Hair {
    pub strands: Vec<Strand>,
    /// How thickly hair covers each vertex, 0 to 1.
    pub cover: Vec<f32>,
    guides: Vec<Guide>,
    skull: Skull,
}

fn bary_point(p: &[V3], tri: [u32; 3], b: V3) -> V3 {
    let mut o = [0.0f32; 3];
    for k in 0..3 {
        for c in 0..3 {
            o[c] += p[tri[k] as usize][c] * b[k];
        }
    }
    o
}

/// Orthonormal axes of a triangle: edge, normal and their cross product.
fn tri_axes(p: &[V3], tri: [u32; 3]) -> [V3; 3] {
    let [a, b, c] = tri.map(|i| p[i as usize]);
    let x = norm(sub(b, a));
    let n = norm(cross(sub(b, a), sub(c, a)));
    [x, n, cross(x, n)]
}
fn to_axes(m: [V3; 3], v: V3) -> V3 {
    m.map(|a| dot(a, v))
}
fn from_axes(m: [V3; 3], v: V3) -> V3 {
    add(add(scale(m[0], v[0]), scale(m[1], v[1])), scale(m[2], v[2]))
}

/// Angle around the head in degrees (0 front, 180 back) for a neutral-space point.
fn azimuth(p: V3) -> f32 {
    libm::atan2f(p[0].abs(), p[2] - 3.0).to_degrees()
}

/// Height of the hairline at each angle around the head.
fn hairline(azimuth: f32) -> f32 {
    const LINE: [[f32; 2]; 10] = [
        [0.0, 168.4],
        [25.0, 168.3],
        [42.0, 167.2],
        [56.0, 166.0],
        [68.0, 163.2],
        [78.0, 160.6],
        [88.0, 162.9],
        [112.0, 162.2],
        [132.0, 157.6],
        [180.0, 155.2],
    ];
    let i = LINE.partition_point(|k| k[0] <= azimuth).clamp(1, LINE.len() - 1);
    let (a, b) = (LINE[i - 1], LINE[i]);
    a[1] + (b[1] - a[1]) * ((azimuth - a[0]) / (b[0] - a[0])).clamp(0.0, 1.0)
}

struct Groomer<'a> {
    head: &'a Head,
    skull: &'a Skull,
    style: &'a HairStyle,
}

impl Groomer<'_> {
    /// Coverage 0..1 of a scalp point, in the base head's space so identity cannot move the hairline.
    fn density(&self, base: V3) -> f32 {
        let line = hairline(azimuth(base));
        // Ears stand proud of the skull below their own top.
        if base[0].abs() > 7.35 && base[1] < 162.9 && base[2] > -0.8 {
            return 0.0;
        }
        smoothstep(line - 0.15, line + 0.6, base[1])
    }

    /// Grow one strand from a root in neutral space.
    fn grow(&self, root: V3, normal: V3, base: V3, rng: &mut Rng, stray: f32) -> [V3; NODES] {
        let s = self.style;
        let crown = smoothstep(165.5, 170.0, base[1]);
        let back = smoothstep(80.0, 150.0, azimuth(base));
        let edge = smoothstep(0.0, 2.2, base[1] - hairline(azimuth(base)));
        let mut length = s.sides * (0.55 + 0.45 * edge) + (s.top - s.sides) * crown * (1.0 - 0.35 * back);
        length *= rng.range(0.82, 1.08);
        let step = length / (NODES - 1) as f32;

        // Combed from a side part: across and forward on top, down and back on the sides.
        let part = smoothstep(-3.4, -2.2, base[0]) * 2.0 - 1.0;
        let top = [0.75 * part, 0.0, 0.55 - 1.0 * back];
        let side = [0.0, -0.9, -0.35 + 0.1 * back];
        let comb = add(scale(top, crown), scale(side, 1.0 - crown));
        let jitter: V3 = std::array::from_fn(|_| rng.range(-1.0, 1.0));
        let (phase, turns) = (rng.range(0.0, TAU), 1.2 + 5.0 * s.curl);
        let u = norm(cross(normal, [0.3, 0.2, 1.0]));
        let v = cross(normal, u);

        let mut out = [root; NODES];
        let mut p = root;
        for (i, o) in out.iter_mut().enumerate().skip(1) {
            let t = (i - 1) as f32 / (NODES - 2) as f32;
            let (dist, up) = self.skull.sample(p);
            let up = if dist == f32::MAX { normal } else { up };
            let flat = sub(comb, scale(up, dot(comb, up)));
            // Stand up at the root, then lie down along the comb.
            let lift = (0.22 + 0.80 * crown) * (1.0 - t) * (1.0 - t) + 0.04;
            let mut d = add(scale(up, lift), scale(flat, 0.35 + t));
            d = mad(d, [0.0, -1.0, 0.0], 0.30 * t * t);
            d = mad(d, jitter, (0.05 + 0.35 * stray) * (0.4 + t));
            let (ca, sa) = (cos(phase + turns * TAU * t), sin(phase + turns * TAU * t));
            d = add(d, scale(add(scale(u, ca), scale(v, sa)), s.curl * 0.9));
            if i == 1 {
                d = add(scale(normal, 0.6), scale(norm(d), 0.6));
            }
            p = mad(p, norm(d), step);
            let (dist, up) = self.skull.sample(p);
            let floor = CLEARANCE + 0.05 + 0.25 * t.min(0.4);
            if dist < floor {
                p = mad(p, up, floor - dist);
            }
            *o = p;
        }
        out
    }
}

fn scatter(rng: &mut Rng, tris: &[([u32; 3], f32)], total: f32) -> ([u32; 3], V3) {
    let pick = rng.unit() * total;
    let i = tris.partition_point(|t| t.1 <= pick).min(tris.len() - 1);
    let (mut a, mut b) = (rng.unit(), rng.unit());
    if a + b > 1.0 {
        (a, b) = (1.0 - a, 1.0 - b);
    }
    (tris[i].0, [1.0 - a - b, a, b])
}

impl Hair {
    pub fn new(head: &Head, style: &HairStyle, profile: Profile) -> Hair {
        let skull = Skull::new(head);
        let a = &*head.asset;
        let g = Groomer { head, skull: &skull, style };
        let mut rng = Rng(style.seed);
        let mut total = 0.0f32;
        let tris: Vec<([u32; 3], f32)> = a
            .faces
            .iter()
            .filter(|f| f.iter().all(|i| (*i as usize) < a.mhr_vertices))
            .filter_map(|f| {
                let [p, q, r] = f.map(|i| a.base[i as usize]);
                let c = scale(add(add(p, q), r), 1.0 / 3.0);
                let hairy = c[1] > 154.0 && f.iter().any(|i| g.density(a.base[*i as usize]) > 0.0);
                hairy.then(|| {
                    total += 0.5 * len(cross(sub(q, p), sub(r, p)));
                    (*f, total)
                })
            })
            .collect();

        let root = |rng: &mut Rng| {
            loop {
                let (tri, bary) = scatter(rng, &tris, total);
                let base = bary_point(&a.base, tri, bary);
                if rng.unit() < g.density(base) {
                    let p = bary_point(&g.head.neutral, tri, bary);
                    let n = norm(bary_point(&g.head.neutral_normals, tri, bary));
                    return (tri, bary, base, p, n);
                }
            }
        };

        // Guides: best-candidate sampling spreads them evenly.
        let mut guides: Vec<Guide> = Vec::with_capacity(profile.guides);
        while guides.len() < profile.guides {
            let mut best = None;
            for _ in 0..8 {
                let c = root(&mut rng);
                let near = guides.iter().map(|g| len(sub(g.rest[0], c.3))).fold(f32::MAX, f32::min);
                if best.as_ref().is_none_or(|(d, _)| near > *d) {
                    best = Some((near, c));
                }
            }
            let (_, (tri, bary, base, p, n)) = best.expect("eight candidates were drawn");
            let rest = g.grow(p, n, base, &mut rng, 0.0);
            guides.push(Guide { tri, bary, rest, frame: qfrom_to(E3, norm(sub(rest[1], rest[0]))) });
        }

        let mut strands = Vec::with_capacity(profile.strands + 2000);
        for _ in 0..profile.strands {
            let (tri, bary, base, p, n) = root(&mut rng);
            let stray = if rng.unit() < style.frizz * 0.35 { rng.range(0.3, 1.0) } else { rng.unit() * 0.12 };
            let mut rest = g.grow(p, n, base, &mut rng, stray);
            let mut near = [(f32::MAX, 0u32); 3];
            for (i, g) in guides.iter().enumerate() {
                let d = len(sub(g.rest[0], p));
                if d < near[2].0 {
                    near[2] = (d, i as u32);
                    near.sort_by(|a, b| a.0.total_cmp(&b.0));
                }
            }
            let w = near.map(|(d, _)| 1.0 / (d * d + 0.02));
            let sum = w[0] + w[1] + w[2];
            let pull = style.clump * (1.0 - stray);
            let lead = &guides[near[0].1 as usize].rest;
            for i in 1..NODES {
                let t = i as f32 / (NODES - 1) as f32;
                rest[i] = lerp(rest[i], lead[i], 0.75 * pull * t * t);
                let (d, up) = skull.sample(rest[i]);
                if d < CLEARANCE {
                    rest[i] = mad(rest[i], up, CLEARANCE - d);
                }
            }
            strands.push(Strand {
                kind: Kind::Scalp,
                tri,
                bary,
                guides: near.map(|n| n.1),
                weights: w.map(|w| w / sum),
                rest: rest.map(|r| sub(r, p)),
                width: profile.strand_radius * rng.range(0.8, 1.15),
                tone: rng.unit(),
            });
        }
        brows(head, &mut rng, &mut strands);
        lashes(head, &mut rng, &mut strands);
        let cover = (0..a.base.len())
            .map(|i| if i < a.mhr_vertices && a.base[i][1] > 154.0 { g.density(a.base[i]) } else { 0.0 })
            .collect();
        Hair { strands, cover, guides, skull }
    }

    pub fn guide_count(&self) -> usize {
        self.guides.len()
    }

    /// Position of one node of a rendered strand. The hair shader computes the same thing.
    pub fn strand_point(&self, s: &Strand, node: usize, f: &Frame) -> V3 {
        let p = &f.geometry.positions;
        let root = bary_point(p, s.tri, s.bary);
        if node == 0 {
            return root;
        }
        match s.kind {
            Kind::Fixed => add(root, from_axes(tri_axes(p, s.tri), s.rest[node])),
            Kind::Scalp => {
                let mut o = add(root, scale(qrot(f.geometry.head.q, s.rest[node]), f.geometry.head.s));
                for k in 0..3 {
                    o = mad(o, f.guides[s.guides[k] as usize][node], s.weights[k]);
                }
                o
            }
        }
    }
}

/// Short hairs that ride on the skin.
fn fixed(
    head: &Head,
    tri: [u32; 3],
    bary: V3,
    dirs: [V3; NODES],
    length: f32,
    width: f32,
    tone: f32,
) -> Strand {
    let m = tri_axes(&head.neutral, tri);
    let mut rest = [[0.0; 3]; NODES];
    for i in 1..NODES {
        rest[i] = add(rest[i - 1], to_axes(m, scale(norm(dirs[i]), length / (NODES - 1) as f32)));
    }
    Strand { kind: Kind::Fixed, tri, bary, guides: [0; 3], weights: [0.0; 3], rest, width, tone }
}

fn brows(head: &Head, rng: &mut Rng, out: &mut Vec<Strand>) {
    let a = &*head.asset;
    // Front-facing skin around the brow ridge, searched in the front view.
    let near: Vec<[u32; 3]> = a
        .faces
        .iter()
        .filter(|f| {
            f.iter().all(|i| {
                let p = a.base[*i as usize];
                (*i as usize) < a.mhr_vertices
                    && (162.8..167.5).contains(&p[1])
                    && p[0].abs() < 7.0
                    && p[2] > 6.0
            })
        })
        .copied()
        .collect();
    let find = |x: f32, y: f32| {
        let mut hit: Option<([u32; 3], V3, f32)> = None;
        for t in &near {
            let [p, q, r] = t.map(|i| a.base[i as usize]);
            let d = (q[1] - r[1]) * (p[0] - r[0]) + (r[0] - q[0]) * (p[1] - r[1]);
            if d.abs() < 1e-7 {
                continue;
            }
            let u = ((q[1] - r[1]) * (x - r[0]) + (r[0] - q[0]) * (y - r[1])) / d;
            let v = ((r[1] - p[1]) * (x - r[0]) + (p[0] - r[0]) * (y - r[1])) / d;
            let b = [u, v, 1.0 - u - v];
            if b.iter().all(|c| *c >= 0.0) {
                let z = p[2] * b[0] + q[2] * b[1] + r[2] * b[2];
                if hit.is_none_or(|h| z > h.2) {
                    hit = Some((*t, b, z));
                }
            }
        }
        hit
    };
    for side in [1.0f32, -1.0] {
        for _ in 0..640 {
            let t = rng.unit();
            let across = rng.range(-1.0, 1.0);
            let x = 1.35 + 4.15 * t;
            let arch = 164.25 + 1.05 * smoothstep(0.0, 0.66, t) - 1.15 * smoothstep(0.66, 1.0, t);
            let half = 0.42 * smoothstep(-0.25, 0.2, t) * (1.0 - 0.72 * smoothstep(0.45, 1.0, t));
            let Some((tri, bary, _)) = find(side * x, arch + across * half) else {
                continue;
            };
            let n = norm(bary_point(&head.neutral_normals, tri, bary));
            // Upright at the nose, lying outward along the tail.
            let lay = smoothstep(0.0, 0.3, t);
            let dir = [
                side * (0.25 + 0.9 * lay),
                0.95 - 0.8 * lay - 0.35 * across * lay - 0.5 * smoothstep(0.6, 1.0, t),
                0.0,
            ];
            let j: V3 = std::array::from_fn(|_| rng.range(-0.16, 0.16));
            let flat = add(sub(dir, scale(n, dot(dir, n))), j);
            let dirs = std::array::from_fn(|i| mad(flat, n, 0.55 - 0.75 * i as f32 / NODES as f32));
            out.push(fixed(head, tri, bary, dirs, rng.range(0.55, 0.85), 0.0072, rng.unit()));
        }
    }
}

fn lashes(head: &Head, rng: &mut Rng, out: &mut Vec<Strand>) {
    let a = &*head.asset;
    for (rim, (side, shut)) in a.lid_rims.iter().zip([(1.0f32, "eyesClosed_L"), (-1.0, "eyesClosed_R")]) {
        let shut = a.identity_count + a.expression(shut).expect("asset has 72 named shapes");
        let xs: Vec<f32> = rim.iter().map(|i| a.base[*i as usize][0].abs()).collect();
        let (lo, hi) =
            (xs.iter().copied().fold(f32::MAX, f32::min), xs.iter().copied().fold(f32::MIN, f32::max));
        for i in 0..rim.len() {
            let (p, q) = (rim[i], rim[(i + 1) % rim.len()]);
            // The skin triangle that owns this stretch of rim.
            let Some(tri) = a.faces.iter().find(|f| {
                f.contains(&p) && f.contains(&q) && f.iter().all(|v| (*v as usize) < a.mhr_vertices)
            }) else {
                continue;
            };
            let upper = -a.shapes.at(shut, p)[1] > 0.12;
            let gap = len(sub(a.base[p as usize], a.base[q as usize]));
            let count = (gap * if upper { 34.0 } else { 13.0 }) as usize;
            for _ in 0..count {
                let t = rng.unit();
                let bary = std::array::from_fn(|k| {
                    if tri[k] == p {
                        1.0 - t
                    } else if tri[k] == q {
                        t
                    } else {
                        0.0
                    }
                });
                let x = bary_point(&a.base, *tri, bary)[0].abs();
                let u = ((x - lo) / (hi - lo)).clamp(0.0, 1.0);
                if u < 0.12 || u > 0.985 {
                    continue;
                }
                let fan = side * (u - 0.38) * 1.1 + rng.range(-0.12, 0.12);
                let (rise, size) = if upper { (1.0, 0.62 + 0.30 * u) } else { (-0.75, 0.34 + 0.12 * u) };
                let dirs = std::array::from_fn(|k| {
                    let s = k as f32 / (NODES - 1) as f32;
                    [fan, rise * (-0.12 + 1.15 * s), 1.0 - 0.45 * s]
                });
                out.push(fixed(head, *tri, bary, dirs, size * rng.range(0.75, 1.05), 0.0068, 0.0));
            }
        }
    }
}

/// Live state of the simulated guides.
pub(crate) struct Guides {
    rods: Vec<Rod>,
}
impl Guides {
    pub fn new(hair: &Hair) -> Guides {
        Guides { rods: hair.guides.iter().map(|g| Rod::new(&g.rest, RodParams::HUMAN_HAIR)).collect() }
    }

    /// Advance one tick while the head moves from `from` to `to`.
    pub fn step(&mut self, hair: &Hair, from: &Geometry, to: &Geometry, wind: V3, dt: f32, substeps: u32) {
        let h = dt / substeps as f32;
        let (qa, mut qb) = (from.head.q, to.head.q);
        if qa[0] * qb[0] + qa[1] * qb[1] + qa[2] * qb[2] + qa[3] * qb[3] < 0.0 {
            qb = qb.map(|x| -x);
        }
        for (rod, g) in self.rods.iter_mut().zip(&hair.guides) {
            let (a, b) =
                (bary_point(&from.positions, g.tri, g.bary), bary_point(&to.positions, g.tri, g.bary));
            for s in 1..=substeps {
                let t = s as f32 / substeps as f32;
                let q = qnorm(std::array::from_fn(|k| qa[k] + (qb[k] - qa[k]) * t));
                let head = Xf { t: lerp(from.head.t, to.head.t, t), q, s: to.head.s };
                rod.advance(h, lerp(a, b, t), qnorm(qmul(q, g.frame)), wind, 7.0, |p| {
                    let (d, n) = hair.skull.sample(head.unapply(p));
                    (d < CLEARANCE).then(|| (qrot(head.q, n), (CLEARANCE - d) * head.s))
                });
            }
        }
    }

    /// Each guide's bend away from its groomed shape, in world axes.
    pub fn offsets(&self, hair: &Hair, geometry: &Geometry, out: &mut Vec<[V3; NODES]>) {
        out.clear();
        out.extend(self.rods.iter().zip(&hair.guides).map(|(r, g)| {
            std::array::from_fn(|i| {
                let rest = scale(qrot(geometry.head.q, sub(g.rest[i], g.rest[0])), geometry.head.s);
                sub(sub(r.x[i], r.x[0]), rest)
            })
        }));
    }

    /// Worst relative stretch and worst depth inside the head in cm.
    pub fn health(&self, hair: &Hair, head: Xf) -> (f32, f32) {
        let stretch = self.rods.iter().map(Rod::worst_stretch).fold(0.0, f32::max);
        let depth = self
            .rods
            .iter()
            .flat_map(|r| r.x[2..].iter())
            .map(|p| -hair.skull.sample(head.unapply(*p)).0)
            .fold(0.0, f32::max);
        (stretch, depth)
    }
}
