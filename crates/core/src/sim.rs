//! Fixed-tick simulation, and takes baked for random access.
use std::sync::Arc;

use crate::{
    Error,
    body::{Pose, Posture},
    control::{Controls, Scene},
    err,
    hair::{Guides, Hair, HairStyle, NODES},
    head::{Geometry, Head},
    math::V3,
    muscles::{Activations, Map, SHAPES, activate},
};

pub const TICKS_PER_SECOND: u32 = 120;
pub const DT: f32 = 1.0 / TICKS_PER_SECOND as f32;

/// How much work to spend. The model is the same in every profile.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Profile {
    pub guides: usize,
    pub strands: usize,
    pub substeps: u32,
    /// Rendered radius in cm; fewer strands are drawn thicker to keep coverage.
    pub strand_radius: f32,
}
impl Profile {
    pub const LIVE: Profile = Profile { guides: 220, strands: 22_000, substeps: 1, strand_radius: 0.0105 };
    pub const VIDEO: Profile = Profile { guides: 700, strands: 70_000, substeps: 4, strand_radius: 0.0062 };
}

/// Everything a renderer needs for one picture.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Frame {
    pub geometry: Geometry,
    /// Per-guide bend offsets in world axes.
    pub guides: Vec<[V3; NODES]>,
    /// Gaze yaw and pitch in radians, relative to the head.
    pub gaze: [f32; 2],
}

/// Turns activations, head angles and gaze into a posed face.
struct Actor {
    head: Arc<Head>,
    map: Map,
    look: [[usize; 4]; 2],
    lids: [usize; 2],
}

/// MHR's neutral eyes are wide open; a relaxed lid covers the top of the iris.
const REST_LID: f32 = 0.10;

/// The state that evolves over time, apart from hair.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
struct State {
    muscles: Activations,
    head: V3,
    gaze: [f32; 2],
    body: Posture,
}

impl Actor {
    fn new(head: Arc<Head>) -> Actor {
        let map = Map::new(&head.asset.expressions);
        let look = ["L", "R"].map(|s| {
            ["Left", "Right", "Up", "Down"].map(|d| {
                head.asset.expression(&format!("eyesLook{d}_{s}")).expect("asset has 72 named shapes")
            })
        });
        let lids = ["L", "R"]
            .map(|s| head.asset.expression(&format!("eyesClosed_{s}")).expect("asset has 72 named shapes"));
        Actor { head, map, look, lids }
    }

    fn pose(&self, b: &State, out: &mut Geometry) {
        let mut w: [f32; SHAPES] = self.map.weights(&b.muscles);
        for shut in self.lids {
            w[shut] = w[shut].max(REST_LID);
        }
        for eye in self.look {
            // The lids follow the eyeball.
            w[eye[0]] = (b.gaze[0] / 35.0).clamp(0.0, 1.0);
            w[eye[1]] = (-b.gaze[0] / 35.0).clamp(0.0, 1.0);
            w[eye[2]] = (b.gaze[1] / 28.0).clamp(0.0, 1.0);
            w[eye[3]] = (-b.gaze[1] / 28.0).clamp(0.0, 1.0);
        }
        let r = b.head.map(f32::to_radians);
        let neck = [0.4 * r[0], 0.4 * r[1], 0.4 * r[2], 0.6 * r[0], 0.6 * r[1], 0.6 * r[2]];
        let pose = match &self.head.asset.body {
            Some(figure) => figure.rig.pose(&b.body, neck),
            None => Pose::from(&neck[..]),
        };
        self.head.evaluate(&w, &pose, out);
    }
}

/// A running character.
pub struct Sim {
    actor: Actor,
    pub hair: Arc<Hair>,
    guides: Guides,
    profile: Profile,
    state: State,
    previous: Geometry,
    frame: Frame,
}

impl Sim {
    pub fn new(head: Arc<Head>, style: &HairStyle, profile: Profile) -> Sim {
        let hair = Arc::new(Hair::new(&head, style, profile));
        Sim::with_hair(head, hair, profile)
    }

    /// Start from an existing groom, which is the slow part to build.
    pub fn with_hair(head: Arc<Head>, hair: Arc<Hair>, profile: Profile) -> Sim {
        let actor = Actor::new(head);
        let mut frame = Frame::default();
        actor.pose(&State::default(), &mut frame.geometry);
        let guides = Guides::new(&hair);
        guides.offsets(&hair, &frame.geometry, &mut frame.guides);
        Sim { actor, guides, hair, profile, state: State::default(), previous: frame.geometry.clone(), frame }
    }

    /// Move into the first pose over half a second, then let the hair settle.
    pub fn preroll(&mut self, start: &Controls) {
        for i in 1..=TICKS_PER_SECOND {
            let t = (i as f32 / 60.0).min(1.0);
            let mut c = *start;
            c.head = c.head.map(|x| x * t);
            c.body = Posture::default().toward(&start.body, t);
            self.step(&c);
        }
    }

    /// Advance by one tick (1/120 s).
    pub fn step(&mut self, c: &Controls) {
        for (a, target) in self.state.muscles.0.iter_mut().zip(c.muscles.0) {
            *a = activate(*a, target, DT);
        }
        self.state.head = c.head;
        self.state.gaze = c.gaze;
        self.state.body = c.body;
        std::mem::swap(&mut self.previous, &mut self.frame.geometry);
        self.actor.pose(&self.state, &mut self.frame.geometry);
        self.guides.step(&self.hair, &self.previous, &self.frame.geometry, c.wind, DT, self.profile.substeps);
        self.guides.offsets(&self.hair, &self.frame.geometry, &mut self.frame.guides);
        self.frame.gaze = c.gaze.map(f32::to_radians);
    }

    pub fn frame(&self) -> &Frame {
        &self.frame
    }

    /// Worst segment stretch (ratio) and worst depth inside the head (cm).
    pub fn hair_health(&self) -> (f32, f32) {
        self.guides.health(&self.hair, self.frame.geometry.head)
    }
}

/// A finished take. Any frame can be read in any order.
pub struct Take {
    actor: Actor,
    pub hair: Arc<Hair>,
    cache: Vec<(State, Vec<[V3; NODES]>)>,
}

impl Take {
    pub fn bake(head: Arc<Head>, scene: &Scene, profile: Profile) -> Result<Take, Error> {
        Take::bake_at(head, scene, profile, scene.fps)
    }

    /// Bake at another frame rate, such as a video model's 16 fps. Each frame takes the nearest
    /// simulation tick, so a rate that does not divide 120 is off by at most 4.2 ms.
    pub fn bake_at(head: Arc<Head>, scene: &Scene, profile: Profile, fps: u32) -> Result<Take, Error> {
        if !(1..=TICKS_PER_SECOND).contains(&fps) {
            return err(format!("fps must be between 1 and {TICKS_PER_SECOND}"));
        }
        scene.suits(&head.asset)?;
        if scene.holds != head.asset.holds {
            return err("the person does not hold what the scene says; make them with `Head::cast`");
        }
        if scene.build != head.asset.build {
            return err(
                "the person does not have the build that the scene says; make them with `Head::cast`",
            );
        }
        let frames = (scene.duration * fps as f32).round() as usize;
        if frames == 0 {
            return err("the scene is shorter than one frame");
        }
        let mut sim = Sim::new(head.clone(), &scene.hair, profile);
        sim.preroll(&scene.controls(0.0));
        let mut cache = Vec::with_capacity(frames);
        cache.push((sim.state, sim.frame.guides.clone()));
        let mut tick = 0;
        for f in 1..frames {
            let due = (f * TICKS_PER_SECOND as usize * 2 + fps as usize) / (fps as usize * 2);
            while tick < due {
                tick += 1;
                sim.step(&scene.controls(tick as f32 * DT));
            }
            cache.push((sim.state, sim.frame.guides.clone()));
        }
        Ok(Take { actor: Actor::new(head), hair: sim.hair.clone(), cache })
    }

    pub fn len(&self) -> usize {
        self.cache.len()
    }
    pub fn is_empty(&self) -> bool {
        self.cache.is_empty()
    }

    /// Frame `n`, clamped to the end of the take.
    pub fn frame(&self, n: usize) -> Frame {
        let (state, guides) = &self.cache[n.min(self.cache.len() - 1)];
        let mut f =
            Frame { guides: guides.clone(), gaze: state.gaze.map(f32::to_radians), ..Frame::default() };
        self.actor.pose(state, &mut f.geometry);
        f
    }
}

/// FNV-1a hash of one second of live simulation, down to the last bit of every coordinate.
/// Native and WASM builds must agree (test T9).
pub fn fingerprint(head: Arc<Head>, scene: &Scene) -> u64 {
    let mut sim = Sim::new(head, &scene.hair, Profile::LIVE);
    let mut h = 0xcbf2_9ce4_8422_2325u64;
    let mut eat = |v: &V3| {
        for b in v.iter().flat_map(|x| x.to_bits().to_le_bytes()) {
            h = (h ^ u64::from(b)).wrapping_mul(0x100_0000_01b3);
        }
    };
    for s in sim.hair.strands.iter().step_by(97) {
        s.rest.iter().for_each(&mut eat);
    }
    // Start mid-scene so that several muscles, the head and the hair are all moving.
    for tick in 0..TICKS_PER_SECOND {
        sim.step(&scene.controls(scene.duration * 0.6 + tick as f32 * DT));
    }
    sim.frame.geometry.positions.iter().chain(&sim.frame.geometry.normals).for_each(&mut eat);
    sim.frame.guides.iter().flatten().for_each(&mut eat);
    h
}
