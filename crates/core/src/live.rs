//! A live character driven by wall-clock time: idle life plus incoming controls.
use std::sync::Arc;

use crate::{
    Error,
    control::{Controls, Scene, blink_curve},
    hair::{Hair, HairStyle},
    head::Head,
    math::{Rng, sin},
    sim::{DT, Frame, Profile, Sim, TICKS_PER_SECOND},
};

/// Tick length in double precision, so that a 60 fps frame is exactly two ticks.
const TICK: f64 = 1.0 / TICKS_PER_SECOND as f64;

/// Longest catch-up after a stall. Beyond this the character simply pauses.
const MAX_TICKS: u32 = 12;

pub struct Live {
    sim: Sim,
    target: Controls,
    shown: Controls,
    owed: f64,
    ticks: u64,
    /// Blinks and breathing sway while nothing else is asked for.
    pub idle: bool,
    rng: Rng,
    next_blink: f32,
    blink_at: f32,
    scene: Option<(Scene, u64)>,
}

impl Live {
    pub fn new(head: Arc<Head>, style: &HairStyle) -> Live {
        let hair = Arc::new(Hair::new(&head, style, Profile::LIVE));
        Live::with_hair(head, hair)
    }

    pub fn with_hair(head: Arc<Head>, hair: Arc<Hair>) -> Live {
        let mut sim = Sim::with_hair(head, hair, Profile::LIVE);
        sim.preroll(&Controls::default());
        Live {
            sim,
            target: Controls::default(),
            shown: Controls::default(),
            owed: 0.0,
            ticks: 0,
            idle: true,
            rng: Rng(5),
            next_blink: 1.4,
            blink_at: f32::MIN,
            scene: None,
        }
    }

    pub fn hair(&self) -> &Hair {
        &self.sim.hair
    }
    pub fn frame(&self) -> &Frame {
        self.sim.frame()
    }

    /// Apply a JSON control patch (see `Controls::merge_json`).
    pub fn control(&mut self, json: &str) -> Result<(), Error> {
        self.target.merge_json(json)
    }

    /// Play a scene once, then return to live control. The scene's own groom is ignored.
    pub fn play(&mut self, scene: Scene) {
        self.scene = Some((scene, self.ticks));
    }

    /// Advance by `seconds` of real time. Returns the ticks simulated.
    pub fn advance(&mut self, seconds: f64) -> u32 {
        self.owed += seconds.max(0.0);
        let due = (self.owed / TICK) as u32;
        self.owed -= f64::from(due) * TICK;
        let n = due.min(MAX_TICKS);
        for _ in 0..n {
            self.tick();
        }
        n
    }

    fn tick(&mut self) {
        self.ticks += 1;
        let now = self.ticks as f32 * DT;
        if let Some((scene, began)) = &self.scene {
            let t = (self.ticks - began) as f32 * DT;
            if t <= scene.duration {
                self.shown = scene.controls(t);
                self.sim.step(&self.shown);
                return;
            }
            self.scene = None;
        }
        // Ease toward the target so that slider jumps and network jitter do not snap the head.
        let ease = |a: f32, b: f32, rate: f32| a + (b - a) * rate;
        for k in 0..3 {
            self.shown.head[k] = ease(self.shown.head[k], self.target.head[k], 0.075);
            self.shown.wind[k] = ease(self.shown.wind[k], self.target.wind[k], 0.04);
        }
        for k in 0..2 {
            self.shown.gaze[k] = ease(self.shown.gaze[k], self.target.gaze[k], 0.20);
        }
        self.shown.muscles = self.target.muscles;
        let mut c = self.shown;
        if self.idle {
            c.head[0] += 1.1 * sin(now * 0.61) + 0.5 * sin(now * 1.37);
            c.head[1] += 0.7 * sin(now * 0.47 + 1.0);
            c.head[2] += 0.6 * sin(now * 1.45);
            if now > self.next_blink {
                self.blink_at = now;
                self.next_blink = now + self.rng.range(2.2, 5.5);
            }
            c.blink(blink_curve(now - self.blink_at));
        }
        self.sim.step(&c.limited());
    }
}
