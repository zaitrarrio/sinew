//! Posture: named body channels, the relaxed standing pose, and legs that keep the feet where they stand (ADR-010).
//!
//! MHR's joint angles are measured from its bind pose, which is an A-pose, and about axes that suit the mesh.
//! Channels are measured from a person standing with straight hanging limbs, in the words an animator would use.
use std::collections::BTreeMap;

use crate::{
    Error,
    asset::Asset,
    err,
    math::{
        M3, V3, Xf, acos, add, asin, atan2, cos, cross, dot, len, mat_apply, mat_mul, mat_of, mat_rot, mat_t,
        mat_tmul, norm, scale, sin, sub,
    },
};

/// One thing the body can be told to do.
pub struct Channel {
    pub name: &'static str,
    pub unit: &'static str,
    /// Value in the relaxed standing pose, which is also what an unkeyed channel holds.
    pub rest: f32,
    pub min: f32,
    pub max: f32,
    pub about: &'static str,
}

const fn ch(
    name: &'static str,
    unit: &'static str,
    [rest, min, max]: [f32; 3],
    about: &'static str,
) -> Channel {
    Channel { name, unit, rest, min, max, about }
}

/// Channels of the body as a whole. Twist, lean and bend have the signs of a scene's `head` tracks.
const TRUNK: &[Channel] = &[
    ch("move_left", "cm", [0.0, -500.0, 500.0], "the whole person, feet too, toward their left"),
    ch("move_forward", "cm", [0.0, -500.0, 500.0], "the whole person, feet too"),
    ch("turn", "deg", [0.0, -360.0, 360.0], "the whole person, feet too, toward their left"),
    ch(
        "weight",
        "-1..1",
        [0.0, -1.0, 1.0],
        "1 stands on the left leg and -1 on the right; the other knee gives",
    ),
    ch("breath", "0..1", [0.0, 0.0, 1.0], "air in the lungs: lifts the chest and shoulders"),
    ch("pelvis_left", "cm", [0.0, -14.0, 14.0], "hips over planted feet"),
    ch("pelvis_up", "cm", [0.0, -60.0, 3.0], "negative bends the knees"),
    ch("pelvis_forward", "cm", [0.0, -20.0, 14.0], "hips over planted feet"),
    ch("pelvis_twist", "deg", [0.0, -35.0, 35.0], "toward their left; the chest follows"),
    ch("pelvis_lean", "deg", [0.0, -15.0, 15.0], "toward their right, which lifts the left hip"),
    ch("pelvis_bend", "deg", [0.0, -20.0, 60.0], "forward from the hips, as in a bow"),
    ch("spine_twist", "deg", [0.0, -50.0, 50.0], "chest toward their left"),
    ch("spine_lean", "deg", [0.0, -35.0, 35.0], "chest toward their right"),
    ch("spine_bend", "deg", [0.0, -25.0, 70.0], "chest forward; negative arches the back"),
];

/// Channels that exist as `name_L` and `name_R`. Positive means the same thing to both sides.
const PAIRED: &[Channel] = &[
    ch("shoulder_up", "deg", [0.0, -6.0, 29.0], "shrug"),
    ch("shoulder_forward", "deg", [0.0, -17.0, 17.0], "hunch; negative pulls the shoulder back"),
    ch("arm_out", "deg", [13.0, -25.0, 150.0], "upper arm away from the side; 90 is a T-pose"),
    ch("arm_forward", "deg", [2.0, -50.0, 170.0], "upper arm to the front; 90 is straight ahead"),
    ch("arm_turn_in", "deg", [22.0, -60.0, 80.0], "upper arm about its own length, toward the belly"),
    ch("elbow_bend", "deg", [16.0, 4.0, 145.0], "0 is straight"),
    ch("forearm_turn_in", "deg", [8.0, -95.0, 80.0], "0 is thumb up, 80 palm down, -90 palm up, elbow at 90"),
    ch("wrist_bend", "deg", [6.0, -70.0, 80.0], "palm toward the forearm"),
    ch("wrist_side", "deg", [0.0, -35.0, 25.0], "hand toward the thumb's side"),
    ch("index_curl", "0..1", [0.22, 0.0, 1.0], "1 is closed"),
    ch("fingers_curl", "0..1", [0.30, 0.0, 1.0], "the other three fingers"),
    ch("thumb_curl", "0..1", [0.25, 0.0, 1.0], "1 folds over a fist"),
    ch("fingers_spread", "0..1", [0.10, 0.0, 1.0], "fingers apart"),
    ch("foot_out", "cm", [0.0, -8.0, 40.0], "where the foot stands, away from the other foot"),
    ch("foot_forward", "cm", [0.0, -60.0, 60.0], "where the foot stands"),
    ch("foot_up", "cm", [0.0, 0.0, 60.0], "off the floor, as in a step"),
    ch("foot_turn_out", "deg", [0.0, -25.0, 60.0], "about the heel"),
    ch("heel_up", "deg", [0.0, 0.0, 40.0], "onto the ball of the foot"),
    ch(
        "leg_free",
        "0..1",
        [0.0, 0.0, 1.0],
        "1 lets the leg hang from the hip and obey the five angles below",
    ),
    ch("hip_forward", "deg", [0.0, -30.0, 120.0], "thigh to the front; only when leg_free"),
    ch("hip_out", "deg", [2.0, -25.0, 60.0], "thigh away from the other; only when leg_free"),
    ch("hip_turn_out", "deg", [6.0, -35.0, 45.0], "thigh about its own length; only when leg_free"),
    ch("knee_bend", "deg", [8.0, 0.0, 150.0], "0 is straight; only when leg_free"),
    ch("ankle_bend", "deg", [0.0, -50.0, 30.0], "toes up; only when leg_free"),
];

/// Total channels, counting left and right separately.
pub const COUNT: usize = TRUNK.len() + PAIRED.len() * 2;

/// Every channel with its name in a scene file: the trunk, then `name_L` and `name_R` in turn.
pub fn channels() -> impl Iterator<Item = (String, &'static Channel)> {
    TRUNK
        .iter()
        .map(|c| (c.name.to_string(), c))
        .chain(PAIRED.iter().flat_map(|c| [(format!("{}_L", c.name), c), (format!("{}_R", c.name), c)]))
}

/// Channel slots for a control name. A paired channel without a suffix means both sides.
pub fn resolve(name: &str) -> Result<Vec<usize>, Error> {
    if let Some(i) = TRUNK.iter().position(|c| c.name == name) {
        return Ok(vec![i]);
    }
    let (stem, sides) = match (name.strip_suffix("_L"), name.strip_suffix("_R")) {
        (Some(s), _) => (s, 0..1),
        (_, Some(s)) => (s, 1..2),
        _ => (name, 0..2),
    };
    if let Some(i) = PAIRED.iter().position(|c| c.name == stem) {
        return Ok(sides.map(|s| TRUNK.len() + i * 2 + s).collect());
    }
    let list = |c: &[Channel]| c.iter().map(|c| c.name).collect::<Vec<_>>().join(", ");
    err(format!(
        "unknown body channel `{name}`; use {}, or with _L, _R or neither: {}",
        list(TRUNK),
        list(PAIRED)
    ))
}

/// A value for every channel. The default is the relaxed standing pose.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Posture(pub [f32; COUNT]);

impl Default for Posture {
    fn default() -> Self {
        let mut p = [0.0; COUNT];
        for (v, c) in p[..TRUNK.len()].iter_mut().zip(TRUNK) {
            *v = c.rest;
        }
        for (v, c) in p[TRUNK.len()..].as_chunks_mut::<2>().0.iter_mut().zip(PAIRED) {
            *v = [c.rest; 2];
        }
        Posture(p)
    }
}

impl Posture {
    /// Set a channel by name, held inside its limits.
    pub fn set(&mut self, name: &str, value: f32) -> Result<(), Error> {
        for i in resolve(name)? {
            self.put(i, value);
        }
        Ok(())
    }

    pub(crate) fn put(&mut self, slot: usize, value: f32) {
        let c = match slot.checked_sub(TRUNK.len()) {
            None => &TRUNK[slot],
            Some(i) => &PAIRED[i / 2],
        };
        self.0[slot] = value.clamp(c.min, c.max);
    }

    /// Part of the way from this posture to another.
    pub fn toward(&self, to: &Posture, t: f32) -> Posture {
        Posture(std::array::from_fn(|i| self.0[i] + (to.0[i] - self.0[i]) * t))
    }

    fn trunk(&self, name: &str) -> f32 {
        self.0[TRUNK.iter().position(|c| c.name == name).expect("a trunk channel")]
    }

    fn side(&self, name: &str, side: usize) -> f32 {
        self.0[TRUNK.len() + PAIRED.iter().position(|c| c.name == name).expect("a paired channel") * 2 + side]
    }
}

/// Where a relaxed person's left heel stands, and how far their feet turn out beyond MHR's own 6 degrees.
const HEEL: V3 = [9.0, 0.0, -11.5];
const TOE_OUT: f32 = 5.0;
/// How far a relaxed stance sinks below MHR's straight-legged bind pose, in cm.
const SOFT_KNEES: f32 = 0.35;
/// The point under the left heel of MHR's bind pose that the foot turns about.
const BIND_HEEL: V3 = [18.3, 0.0, -12.0];
/// A planted leg keeps at least this much bend, because a locked knee snaps.
const LEAST_KNEE: f32 = 4.0;

/// Angles that MHR's bind pose already holds, subtracted so that channels start from straight limbs.
const BIND_ELBOW: f32 = 34.7;
const BIND_FOREARM: f32 = 24.0;

/// A limb hanging straight down: bone along x, then the way the joint below it folds, then the hinge.
const ARM_DOWN: M3 = [[0.0, -1.0, 0.0], [0.0, 0.0, 1.0], [-1.0, 0.0, 0.0]];
const LEG_DOWN: M3 = [[0.0, -1.0, 0.0], [0.0, 0.0, -1.0], [1.0, 0.0, 0.0]];

/// Joint angles for the head, a posture's effect on the rest of the rig, and where the person is.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Pose {
    /// One value for each of the asset's pose parameters, in radians (root translations in MHR units).
    pub angles: Vec<f32>,
    /// Moves the whole person. `None` is not the same as the identity, which would cost a rounding.
    pub place: Option<Xf>,
    /// Weight of the breath shape.
    pub breath: f32,
}

impl From<&[f32]> for Pose {
    fn from(angles: &[f32]) -> Self {
        Pose { angles: angles.to_vec(), ..Pose::default() }
    }
}

/// One joint at rest in its parent.
#[derive(Clone, Copy, Default)]
struct Link {
    offset: V3,
    turn: M3,
}

/// What the solver needs to know about MHR's skeleton. Right limbs mirror left ones and take the same angles,
/// so only the left is stored.
pub struct Rig {
    params: BTreeMap<String, usize>,
    root: V3,
    /// How much higher the hips are than the average person's, for the feet to stand on the same floor.
    lift: f32,
    /// Bind orientation of the collarbone, and the upper arm in it.
    clavicle: M3,
    uparm: Link,
    hip: Link,
    knee: Link,
    ankle: Link,
    heel_bone: Link,
    /// Bind pose of the foot, and its ball joint.
    foot: (V3, M3),
    ball: V3,
}

struct Foot {
    /// Where the heel bone should be, and how it should be turned.
    at: V3,
    turn: M3,
    /// Direction for the knee to point.
    knee: V3,
}

/// Values for one side's parameters.
type Side = Vec<(&'static str, f32)>;

impl Rig {
    pub fn new(asset: &Asset, joints: &BTreeMap<String, usize>) -> Result<Rig, Error> {
        let (bind, built) = (asset.bind(), asset.built());
        let find = |n: &str| match joints.get(n) {
            Some(i) if *i < bind.len() => Ok(*i),
            _ => err(format!("the body asset does not say which joint is {n}")),
        };
        let link = |n: &str| {
            let i = find(n)?;
            let (j, [x, y, z, ..]) = (&asset.joints[i], asset.rest[i]);
            Ok(Link { offset: add(j.offset, [x, y, z]), turn: mat_of(j.prerotation) })
        };
        let world = |n: &str| find(n).map(|i| (bind[i].t, mat_of(bind[i].q)));
        let parent =
            asset.joints[find("l_uparm")?].parent.ok_or_else(|| Error("the arm has no shoulder".into()))?;
        let ankle = find("l_foot")?;
        let rig = Rig {
            params: asset.pose_names.iter().enumerate().map(|(i, n)| (n.clone(), i)).collect(),
            root: world("root")?.0,
            lift: bind[ankle].t[1] - built[ankle].t[1],
            clavicle: mat_of(bind[parent].q),
            uparm: link("l_uparm")?,
            hip: link("l_upleg")?,
            knee: link("l_lowleg")?,
            ankle: link("l_foot")?,
            heel_bone: link("l_subtalar")?,
            foot: world("l_subtalar")?,
            ball: world("l_ball")?.0,
        };
        rig.try_pose(&Posture::default(), [0.0; 6])?;
        Ok(rig)
    }

    /// Joint angles for a posture. `head` is the neck's and the head's twist, lean and bend in radians.
    pub fn pose(&self, p: &Posture, head: [f32; 6]) -> Pose {
        self.try_pose(p, head).expect("the asset's parameters were checked when it was read")
    }

    fn try_pose(&self, p: &Posture, head: [f32; 6]) -> Result<Pose, Error> {
        let mut angles = vec![0.0; self.params.len()];
        let mut put = |name: &str, v: f32| match self.params.get(name) {
            Some(i) => {
                angles[*i] = v;
                Ok(())
            }
            None => err(format!("the body asset has no parameter {name}")),
        };
        for (name, v) in
            ["neck_twist", "neck_lean", "neck_bend", "head_twist", "head_lean", "head_bend"].iter().zip(head)
        {
            put(name, v)?;
        }

        // Standing on one leg carries the hips over it and lifts that side; the spine brings the chest back.
        let (weight, breath) = (p.trunk("weight"), p.trunk("breath"));
        let pelvis = [p.trunk("pelvis_bend"), p.trunk("pelvis_twist"), p.trunk("pelvis_lean") + 4.5 * weight]
            .map(f32::to_radians);
        let mut hips = [
            p.trunk("pelvis_left") + 7.0 * weight,
            p.trunk("pelvis_up") - SOFT_KNEES + self.lift,
            p.trunk("pelvis_forward"),
        ];
        let feet = [0, 1].map(|s| self.foot(p, s));
        let free = [0, 1].map(|s| p.side("leg_free", s));
        // The right leg is solved as a left one in a mirror.
        let view = |s: usize, hips: V3| {
            let flip = if s == 0 { 1.0 } else { -1.0 };
            let turn = euler([pelvis[0], flip * pelvis[1], flip * pelvis[2]]);
            let at = add(self.root, [flip * hips[0], hips[1], hips[2]]);
            (add(at, mat_apply(&turn, self.hip.offset)), turn)
        };
        // Sink until both planted feet are within reach.
        let sink = [0, 1].map(|s| (1.0 - free[s]) * self.beyond(view(s, hips).0, &feet[s]));
        hips[1] -= sink[0].max(sink[1]);

        for (name, v) in ["root_tx", "root_ty", "root_tz"].iter().zip(hips) {
            put(name, v * 0.1)?; // MHR moves the root 10 cm a unit
        }
        for (name, v) in ["root_rx", "root_ry", "root_rz"].iter().zip(pelvis) {
            put(name, v)?;
        }
        let spine = [
            ("twist", p.trunk("spine_twist")),
            ("lean", p.trunk("spine_lean") - 6.0 * weight),
            ("bend", p.trunk("spine_bend")),
        ];
        for (name, v) in spine {
            // Each parameter bends one half of the spine by its share, so the same value gives the whole angle.
            put(&format!("spine_{name}0"), v.to_radians())?;
            put(&format!("spine_{name}1"), v.to_radians())?;
        }
        for (s, letter) in ["l", "r"].iter().enumerate() {
            let (hip, turn) = view(s, hips);
            let leg = self.leg(p, s, hip, &turn, &feet[s], free[s]);
            for (name, v) in self.arm(p, s, breath).into_iter().chain(hand(p, s)).chain(leg) {
                put(&format!("{letter}_{name}"), v)?;
            }
        }

        let half = 0.5 * p.trunk("turn").to_radians();
        let place = Xf {
            t: [p.trunk("move_left"), 0.0, p.trunk("move_forward")],
            q: [0.0, sin(half), 0.0, cos(half)],
            s: 1.0,
        };
        Ok(Pose { angles, place: (place != Xf::default()).then_some(place), breath })
    }

    fn arm(&self, p: &Posture, s: usize, breath: f32) -> Side {
        let at = |name| p.side(name, s);
        let (out, forward) = (at("arm_out").to_radians(), at("arm_forward").to_radians());
        // Past 30 degrees the shoulder blade helps to lift the arm.
        let lift = len([out, forward, 0.0]).to_degrees();
        let up = at("shoulder_up") + 2.0 * breath + 0.17 * (lift - 30.0).max(0.0);
        let shoulder = [0.0, up.min(29.0).to_radians(), at("shoulder_forward").to_radians()];
        let want =
            mat_mul(&mat_mul(&swing(out, forward), &ARM_DOWN), &mat_rot(0, at("arm_turn_in").to_radians()));
        let from = mat_mul(&mat_mul(&self.clavicle, &euler(shoulder)), &self.uparm.turn);
        let [x, y, z] = euler_of(&mat_tmul(&from, &want));
        vec![
            ("clavicle_ry", shoulder[1]),
            ("clavicle_rz", shoulder[2]),
            ("uparm_twist", x),
            ("uparm_ry", y),
            ("uparm_rz", z),
            ("elbow_bend", (at("elbow_bend") - BIND_ELBOW).to_radians()),
            ("lowarm_twist", (at("forearm_turn_in") - BIND_FOREARM).to_radians()),
            ("wrist_ry", at("wrist_side").to_radians()),
            ("wrist_rz", at("wrist_bend").to_radians()),
        ]
    }

    /// Where the left foot (or the right one in a mirror) should be, in the person's own space.
    fn foot(&self, p: &Posture, s: usize) -> Foot {
        let at = |name| p.side(name, s);
        let yaw = mat_rot(1, (TOE_OUT + at("foot_turn_out")).to_radians());
        let roll = mat_rot(0, at("heel_up").to_radians());
        let heel = add(HEEL, [at("foot_out"), at("foot_up"), at("foot_forward")]);
        let about_ball = add(sub(self.ball, BIND_HEEL), mat_apply(&roll, sub(self.foot.0, self.ball)));
        Foot {
            at: add(heel, mat_apply(&yaw, about_ball)),
            turn: mat_mul(&mat_mul(&yaw, &roll), &self.foot.1),
            knee: mat_apply(&yaw, [0.0, 0.0, 1.0]),
        }
    }

    /// The ankle joint when the foot is in place and the ankle bone is not tilted in it.
    fn ankle_over(&self, foot: &Foot) -> V3 {
        let talus = mat_mul(&foot.turn, &mat_t(&self.heel_bone.turn));
        sub(foot.at, mat_apply(&talus, self.heel_bone.offset))
    }

    /// How much too high a hip is for its foot to stay on the floor.
    fn beyond(&self, hip: V3, foot: &Foot) -> f32 {
        let to = sub(hip, self.ankle_over(foot));
        let reach = len(self.reach(LEAST_KNEE.to_radians()));
        let high = (reach * reach - to[0] * to[0] - to[2] * to[2]).max(0.04 * reach * reach).sqrt();
        (to[1] - high).max(0.0)
    }

    /// From the hip to the ankle in the thigh's axes, with the knee bent by `k`.
    fn reach(&self, k: f32) -> V3 {
        add(self.knee.offset, mat_apply(&mat_mul(&self.knee.turn, &mat_rot(2, k)), self.ankle.offset))
    }

    fn leg(&self, p: &Posture, s: usize, hip: V3, pelvis: &M3, foot: &Foot, free: f32) -> Side {
        let at = |name| p.side(name, s);
        let hang = mat_mul(
            &mat_mul(&swing(at("hip_out").to_radians(), at("hip_forward").to_radians()), &LEG_DOWN),
            &mat_rot(0, -at("hip_turn_out").to_radians()),
        );
        let [x, y, z] = euler_of(&mat_tmul(&self.hip.turn, &hang));
        let loose = [x, y, z, at("knee_bend").to_radians(), 0.0, -at("ankle_bend").to_radians(), 0.0];
        let firm = self.stand(hip, pelvis, foot);
        let a: [f32; 7] = std::array::from_fn(|i| firm[i] + (loose[i] - firm[i]) * free);
        vec![
            ("upleg_twist", a[0]),
            ("upleg_ry", a[1]),
            ("upleg_rz", a[2]),
            ("knee_bend", a[3]),
            ("lowleg_twist", a[4]),
            ("foot_bend", a[5]),
            ("foot_lean0", a[6]),
            ("ball_bend", -at("heel_up").to_radians() * (1.0 - free)),
        ]
    }

    /// Two-bone inverse kinematics: angles that put the foot exactly where it belongs.
    fn stand(&self, hip: V3, pelvis: &M3, foot: &Foot) -> [f32; 7] {
        // Hip to ankle has length² = a cos k + b sin k + c for a knee bent by k.
        let thigh = mat_apply(&mat_t(&self.knee.turn), self.knee.offset);
        let shin = self.ankle.offset;
        let (a, b) = (
            2.0 * (thigh[0] * shin[0] + thigh[1] * shin[1]),
            2.0 * (thigh[1] * shin[0] - thigh[0] * shin[1]),
        );
        let c = dot(thigh, thigh) + dot(shin, shin) + 2.0 * thigh[2] * shin[2];
        let from = mat_mul(pelvis, &self.hip.turn);
        let (knee_y, straight) = ([0.0, -1.0, 0.0], atan2(b, a));

        let mut ankle = self.ankle_over(foot);
        let mut out = [0.0; 7];
        // The heel bone sits just below the ankle, so tilting the ankle moves it a little. Three rounds
        // bring that under a micrometre.
        for _ in 0..4 {
            let to = sub(ankle, hip);
            let bent = acos(((dot(to, to) - c) / (a * a + b * b).sqrt()).clamp(-1.0, 1.0));
            let k = straight + bent;
            let leg = mat_mul(&frame(to, foot.knee), &mat_t(&frame(self.reach(k), knee_y)));
            let [x, y, z] = euler_of(&mat_tmul(&from, &leg));

            // Turn the ankle so that the foot lies as asked: about the shin, the ankle's hinge, then the heel's.
            let shin = mat_mul(&mat_mul(&mat_mul(&leg, &self.knee.turn), &mat_rot(2, k)), &self.ankle.turn);
            let want = mat_tmul(&shin, &foot.turn);
            let axis = self.heel_bone.turn[0];
            let side = (axis[0] * axis[0] + axis[1] * axis[1]).sqrt();
            let hinge = acos((want[0][0] / side).clamp(-1.0, 1.0)) - atan2(axis[1], axis[0]);
            let reached = mat_apply(&mat_rot(2, hinge), axis);
            let about = atan2(want[0][2], want[0][1]) - atan2(reached[2], reached[1]);
            let talus = mat_mul(&mat_rot(0, about), &mat_rot(2, hinge));
            let lean = mat_tmul(&mat_mul(&talus, &self.heel_bone.turn), &want);
            out = [x, y, z, k, about, hinge, atan2(lean[1][2], lean[1][1])];
            ankle = sub(foot.at, mat_apply(&mat_mul(&shin, &talus), self.heel_bone.offset));
        }
        out
    }
}

fn hand(p: &Posture, s: usize) -> Side {
    let (index, curl) = (p.side("index_curl", s), p.side("fingers_curl", s));
    let (thumb, spread) = (p.side("thumb_curl", s), p.side("fingers_spread", s));
    let bend = |c: f32, full: f32| (c * full).to_radians().min(1.57);
    let mut out = vec![
        ("thumb0_ry", 0.06 * thumb),
        ("thumb0_rz", 0.12 * thumb),
        ("thumb1_rz", 0.02 * thumb),
        ("thumb2_rz", 0.86 * thumb),
        ("thumb3_rz", 1.15 * thumb),
        ("index1_ry", 0.24 * spread),
        ("middle1_ry", 0.03 * spread),
        ("ring1_ry", -0.14 * spread),
        ("pinky1_ry", -0.30 * spread),
    ];
    let names = [
        ["index1_rz", "index2_rz", "index3_rz"],
        ["middle1_rz", "middle2_rz", "middle3_rz"],
        ["ring1_rz", "ring2_rz", "ring3_rz"],
        ["pinky1_rz", "pinky2_rz", "pinky3_rz"],
    ];
    // A loose hand closes more toward the little finger.
    for (joints, c) in names.iter().zip([index, curl, 1.08 * curl, 1.16 * curl]) {
        out.extend(joints.iter().zip([78.0, 92.0, 62.0]).map(|(n, full)| (*n, bend(c, full))));
    }
    out
}

/// Turns a hanging limb sideways and forward at once. One rotation, so there is no gimbal to lock.
fn swing(out: f32, forward: f32) -> M3 {
    let angle = len([out, forward, 0.0]);
    let s = if angle > 1e-6 { sin(0.5 * angle) / angle } else { 0.5 };
    mat_of([-forward * s, 0.0, out * s, cos(0.5 * angle)])
}

/// Axes with x along `a` and y as near `b` as that allows.
fn frame(a: V3, b: V3) -> M3 {
    let x = norm(a);
    let y = norm(sub(b, scale(x, dot(x, b))));
    [x, y, cross(x, y)]
}

/// MHR's joint rotation: about x, then y, then z.
fn euler([x, y, z]: V3) -> M3 {
    mat_mul(&mat_mul(&mat_rot(2, z), &mat_rot(1, y)), &mat_rot(0, x))
}

/// The angles that `euler` turns into `m`.
fn euler_of(m: &M3) -> V3 {
    [atan2(m[1][2], m[2][2]), -asin(m[0][2].clamp(-1.0, 1.0)), atan2(m[0][1], m[0][0])]
}
