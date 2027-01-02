//! Scene files and live control messages.
use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};

use crate::{
    Error,
    asset::Asset,
    body::{self, Posture},
    build::{self, Build},
    err,
    hair::HairStyle,
    math::{V3, smoothstep},
    muscles::{self, Activations},
    prop::Holds,
    sim::TICKS_PER_SECOND,
};

/// What the character is told to do at one instant.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Controls {
    pub muscles: Activations,
    /// Head twist, lean and bend in degrees; the neck takes 40% of it.
    pub head: V3,
    /// Gaze yaw (toward the character's left) and pitch (up), in degrees.
    pub gaze: [f32; 2],
    /// Air velocity in cm/s.
    pub wind: V3,
    /// Everything below the neck. Only the body asset shows it.
    pub body: Posture,
}

/// A partial update sent by a live client. Absent fields keep their value.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Patch {
    #[serde(default)]
    muscles: BTreeMap<String, f32>,
    head: Option<V3>,
    gaze: Option<[f32; 2]>,
    wind: Option<V3>,
}

impl Controls {
    /// Apply a JSON patch. On error nothing changes.
    pub fn merge_json(&mut self, json: &str) -> Result<(), Error> {
        let p: Patch = serde_json::from_str(json).map_err(|e| Error(format!("bad control message: {e}")))?;
        let mut next = *self;
        for (name, v) in &p.muscles {
            if !v.is_finite() {
                return err(format!("{name} is not a finite number"));
            }
            next.muscles.set(name, *v)?;
        }
        next.head = p.head.unwrap_or(next.head);
        next.gaze = p.gaze.unwrap_or(next.gaze);
        next.wind = p.wind.unwrap_or(next.wind);
        if next.head.iter().chain(&next.gaze).chain(&next.wind).any(|x| !x.is_finite()) {
            return err("head, gaze and wind must be finite numbers");
        }
        *self = next.limited();
        Ok(())
    }

    /// Keep angles and wind inside the range the rig and hair were built for.
    pub fn limited(mut self) -> Controls {
        self.head = [
            self.head[0].clamp(-70.0, 70.0),
            self.head[1].clamp(-35.0, 35.0),
            self.head[2].clamp(-45.0, 45.0),
        ];
        self.gaze = [self.gaze[0].clamp(-35.0, 35.0), self.gaze[1].clamp(-28.0, 28.0)];
        self.wind = self.wind.map(|w| w.clamp(-800.0, 800.0));
        self
    }

    /// Close both eyes to at least `amount`.
    pub fn blink(&mut self, amount: f32) {
        for side in ["orbicularis_oculi_palpebral_L", "orbicularis_oculi_palpebral_R"] {
            let i = muscles::index(side).expect("built-in muscle");
            self.muscles.0[i] = self.muscles.0[i].max(amount);
        }
    }
}

/// The middle of the face in the bind pose.
pub const FACE: V3 = [0.0, 159.6, 3.5];

/// Lid closure `t` seconds after a blink begins: fast shut, slower open.
pub fn blink_curve(t: f32) -> f32 {
    smoothstep(0.0, 0.05, t) * (1.0 - smoothstep(0.10, 0.20, t))
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct HeadTracks {
    pub twist: Vec<[f32; 2]>,
    pub lean: Vec<[f32; 2]>,
    pub bend: Vec<[f32; 2]>,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct GazeTracks {
    pub yaw: Vec<[f32; 2]>,
    pub pitch: Vec<[f32; 2]>,
}

/// A complete take: who, what they do, and how it is framed. Times are in seconds.
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Scene {
    pub version: u32,
    pub fps: u32,
    pub duration: f32,
    /// Up to 45 MHR identity weights; roughly -3 to 3 each.
    #[serde(default)]
    pub identity: Vec<f32>,
    #[serde(default)]
    pub hair: HairStyle,
    /// Blink start times.
    #[serde(default)]
    pub blinks: Vec<f32>,
    /// Muscle name to `[time, activation]` keys.
    #[serde(default)]
    pub muscles: BTreeMap<String, Vec<[f32; 2]>>,
    #[serde(default)]
    pub head: HeadTracks,
    #[serde(default)]
    pub gaze: GazeTracks,
    /// `[time, x, y, z]` keys in cm/s.
    #[serde(default)]
    pub wind: Vec<[f32; 4]>,
    /// `[time, orbit degrees, elevation degrees, distance cm]` keys.
    #[serde(default)]
    pub camera: Vec<[f32; 4]>,
    /// `[time, x, y, z]` keys in cm: the point that the camera looks at and turns about.
    #[serde(default)]
    pub aim: Vec<[f32; 4]>,
    /// Body channel to `[time, value]` keys (see `body::channels`). With this block the whole person is shown.
    pub body: Option<BTreeMap<String, Vec<[f32; 2]>>>,
    /// Part to how much longer or wider this person's bones are than the average person's, in cm (see `build::PARTS`).
    /// Needs `body`.
    #[serde(default, skip_serializing_if = "Build::is_empty")]
    pub build: Build,
    /// What lies in a palm for the whole scene: `{"R": "key"}`. Needs `body`.
    #[serde(default, skip_serializing_if = "Holds::is_empty")]
    pub holds: Holds,
    #[serde(skip)]
    slots: Vec<(usize, String)>,
    #[serde(skip)]
    body_slots: Vec<(usize, String)>,
}

fn sample<const N: usize>(keys: &[[f32; N]], t: f32, empty: [f32; N]) -> [f32; N] {
    let (Some(first), Some(last)) = (keys.first(), keys.last()) else {
        return empty;
    };
    if t <= first[0] {
        return *first;
    }
    if t >= last[0] {
        return *last;
    }
    let i = keys.partition_point(|k| k[0] <= t);
    let (a, b) = (keys[i - 1], keys[i]);
    let u = smoothstep(a[0], b[0], t);
    std::array::from_fn(|k| a[k] + (b[k] - a[k]) * u)
}

fn check<const N: usize>(name: &str, keys: &[[f32; N]]) -> Result<(), Error> {
    if keys.iter().flatten().any(|x| !x.is_finite()) {
        return err(format!("{name}: keys must be finite numbers"));
    }
    if keys.windows(2).any(|w| w[1][0] <= w[0][0]) {
        return err(format!("{name}: key times must increase"));
    }
    Ok(())
}

impl Scene {
    pub fn parse(json: &str) -> Result<Scene, Error> {
        let mut s: Scene = serde_json::from_str(json).map_err(|e| Error(format!("bad scene: {e}")))?;
        if s.version != 1 {
            return err(format!("unsupported scene version {}", s.version));
        }
        if s.fps == 0 || !TICKS_PER_SECOND.is_multiple_of(s.fps) {
            return err(format!("fps must divide {TICKS_PER_SECOND} (24, 30, 40, 60 or 120), not {}", s.fps));
        }
        if !(s.duration > 0.0 && s.duration <= 600.0) {
            return err("duration must be between 0 and 600 seconds");
        }
        if s.identity.len() > 45 || s.identity.iter().any(|x| !x.is_finite()) {
            return err("identity takes at most 45 finite weights");
        }
        s.hair.validate()?;
        for (name, keys) in &s.muscles {
            check(name, keys)?;
            s.slots.extend(muscles::resolve(name)?.into_iter().map(|i| (i, name.clone())));
        }
        check("head.twist", &s.head.twist)?;
        check("head.lean", &s.head.lean)?;
        check("head.bend", &s.head.bend)?;
        check("gaze.yaw", &s.gaze.yaw)?;
        check("gaze.pitch", &s.gaze.pitch)?;
        check("wind", &s.wind)?;
        check("camera", &s.camera)?;
        check("aim", &s.aim)?;
        for (name, keys) in s.body.iter().flatten() {
            check(name, keys)?;
            s.body_slots.extend(body::resolve(name)?.into_iter().map(|i| (i, name.clone())));
        }
        // `elbow_bend` and `elbow_bend_L` may both be keyed; the one that names a side wins.
        s.body_slots.sort_by_key(|(_, name)| name.ends_with("_L") || name.ends_with("_R"));
        build::check(&s.build)?;
        if !s.build.is_empty() && s.body.is_none() {
            return err("build needs a `body` block, because a head has no bones to change");
        }
        if !s.holds.is_empty() && s.body.is_none() {
            return err("holds needs a `body` block, because a head has no hands");
        }
        Ok(s)
    }

    pub fn frames(&self) -> usize {
        (self.duration * self.fps as f32).round() as usize
    }
    pub fn ticks_per_frame(&self) -> usize {
        (TICKS_PER_SECOND / self.fps) as usize
    }

    pub fn controls(&self, t: f32) -> Controls {
        let mut c = Controls::default();
        for (slot, name) in &self.slots {
            // `zygomaticus_major` and `zygomaticus_major_L` may both be keyed; the stronger wins.
            let v = sample(&self.muscles[name], t, [0.0; 2])[1].clamp(0.0, 1.0);
            c.muscles.0[*slot] = c.muscles.0[*slot].max(v);
        }
        for start in &self.blinks {
            c.blink(blink_curve(t - start));
        }
        let one = |k: &[[f32; 2]]| sample(k, t, [0.0; 2])[1];
        c.head = [one(&self.head.twist), one(&self.head.lean), one(&self.head.bend)];
        c.gaze = [one(&self.gaze.yaw), one(&self.gaze.pitch)];
        let [_, x, y, z] = sample(&self.wind, t, [0.0; 4]);
        c.wind = [x, y, z];
        if let Some(tracks) = &self.body {
            for (slot, name) in &self.body_slots {
                if !tracks[name].is_empty() {
                    c.body.put(*slot, one(&tracks[name]));
                }
            }
        }
        c.limited()
    }

    /// Camera orbit and elevation in degrees, and distance in cm.
    pub fn camera(&self, t: f32) -> V3 {
        let [_, orbit, elevation, distance] = sample(&self.camera, t, [0.0, 0.0, 0.0, 70.0]);
        [orbit, elevation, distance]
    }

    /// The point that the camera looks at; the middle of the face unless the scene says otherwise.
    pub fn aim(&self, t: f32) -> V3 {
        let [_, x, y, z] = sample(&self.aim, t, [0.0, FACE[0], FACE[1] + build::rise(&self.build), FACE[2]]);
        [x, y, z]
    }

    /// Whether this asset can play the scene.
    pub fn suits(&self, asset: &Asset) -> Result<(), Error> {
        if self.body.is_some() && asset.body.is_none() {
            return err("this scene has a `body` block, which needs the whole-body asset, assets/body.sinew");
        }
        Ok(())
    }
}
