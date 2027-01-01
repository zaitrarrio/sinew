//! Small vector maths. Transcendentals use `libm` so every target rounds alike.
pub type V3 = [f32; 3];
/// Quaternion as x, y, z, w.
pub type Q = [f32; 4];

pub use libm::{acosf as acos, asinf as asin, atan2f as atan2, cosf as cos, expf as exp, sinf as sin};

pub fn add(a: V3, b: V3) -> V3 {
    [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
}
pub fn sub(a: V3, b: V3) -> V3 {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}
pub fn scale(a: V3, s: f32) -> V3 {
    [a[0] * s, a[1] * s, a[2] * s]
}
/// `a + b * s`
pub fn mad(a: V3, b: V3, s: f32) -> V3 {
    [a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s]
}
pub fn dot(a: V3, b: V3) -> f32 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}
pub fn cross(a: V3, b: V3) -> V3 {
    [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
}
pub fn len(a: V3) -> f32 {
    dot(a, a).sqrt()
}
pub fn norm(a: V3) -> V3 {
    scale(a, 1.0 / len(a).max(1e-12))
}
pub fn lerp(a: V3, b: V3, t: f32) -> V3 {
    mad(a, sub(b, a), t)
}
pub fn smoothstep(a: f32, b: f32, x: f32) -> f32 {
    let t = ((x - a) / (b - a)).clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

pub fn qmul(a: Q, b: Q) -> Q {
    [
        a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1],
        a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
        a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3],
        a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2],
    ]
}
pub fn qconj(q: Q) -> Q {
    [-q[0], -q[1], -q[2], q[3]]
}
pub fn qnorm(q: Q) -> Q {
    let s = 1.0 / (q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]).sqrt().max(1e-12);
    [q[0] * s, q[1] * s, q[2] * s, q[3] * s]
}
pub fn qrot(q: Q, v: V3) -> V3 {
    let a = [q[0], q[1], q[2]];
    let c = cross(a, v);
    let d = cross(a, c);
    [v[0] + 2.0 * (q[3] * c[0] + d[0]), v[1] + 2.0 * (q[3] * c[1] + d[1]), v[2] + 2.0 * (q[3] * c[2] + d[2])]
}
/// Shortest rotation taking unit `a` to unit `b`.
pub fn qfrom_to(a: V3, b: V3) -> Q {
    let w = 1.0 + dot(a, b);
    if w < 1e-6 {
        let side = if a[0].abs() < 0.8 { [1.0, 0.0, 0.0] } else { [0.0, 1.0, 0.0] };
        let c = norm(cross(a, side));
        return [c[0], c[1], c[2], 0.0];
    }
    let c = cross(a, b);
    qnorm([c[0], c[1], c[2], w])
}

/// A 3x3 matrix as columns.
pub type M3 = [V3; 3];

pub fn mat_apply(m: &M3, v: V3) -> V3 {
    add(add(scale(m[0], v[0]), scale(m[1], v[1])), scale(m[2], v[2]))
}
pub fn mat_mul(a: &M3, b: &M3) -> M3 {
    b.map(|c| mat_apply(a, c))
}
pub fn mat_t(m: &M3) -> M3 {
    std::array::from_fn(|r| std::array::from_fn(|c| m[c][r]))
}
/// `a` transposed, times `b`.
pub fn mat_tmul(a: &M3, b: &M3) -> M3 {
    b.map(|c| a.map(|r| dot(r, c)))
}
pub fn mat_of(q: Q) -> M3 {
    [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]].map(|axis| qrot(q, axis))
}
/// Rotation about axis x, y or z (0, 1 or 2).
pub fn mat_rot(axis: usize, angle: f32) -> M3 {
    let mut q = [0.0, 0.0, 0.0, cos(0.5 * angle)];
    q[axis] = sin(0.5 * angle);
    mat_of(q)
}

/// Translation, rotation and uniform scale.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Xf {
    pub t: V3,
    pub q: Q,
    pub s: f32,
}
impl Default for Xf {
    fn default() -> Self {
        Xf { t: [0.0; 3], q: [0.0, 0.0, 0.0, 1.0], s: 1.0 }
    }
}
impl Xf {
    pub fn from_slice(m: &[f32]) -> Xf {
        Xf { t: [m[0], m[1], m[2]], q: qnorm([m[3], m[4], m[5], m[6]]), s: m[7] }
    }
    pub fn then(self, b: Xf) -> Xf {
        Xf { t: self.apply(b.t), q: qnorm(qmul(self.q, b.q)), s: self.s * b.s }
    }
    pub fn apply(self, p: V3) -> V3 {
        add(self.t, qrot(self.q, scale(p, self.s)))
    }
    pub fn unapply(self, p: V3) -> V3 {
        scale(qrot(qconj(self.q), sub(p, self.t)), 1.0 / self.s)
    }
}

/// SplitMix64: small, seedable and identical everywhere.
#[derive(Clone)]
pub struct Rng(pub u64);
impl Rng {
    /// Uniform in 0..1.
    pub fn unit(&mut self) -> f32 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        ((z ^ (z >> 31)) >> 40) as f32 / (1u32 << 24) as f32
    }
    pub fn range(&mut self, a: f32, b: f32) -> f32 {
        a + (b - a) * self.unit()
    }
}
