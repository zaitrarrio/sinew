//! Acceptance tests T1 to T8 from docs/TDD-001-head-slice.md.
use std::sync::{Arc, OnceLock};

use sinew_core::{
    asset::{Asset, Bundle},
    control::{Controls, Scene},
    hair::{Kind, Rod, RodParams},
    head::{Geometry, Head},
    muscles::{self, Activations},
    sim::{DT, Profile, Sim, Take},
};

fn head() -> Arc<Head> {
    static HEAD: OnceLock<Arc<Head>> = OnceLock::new();
    HEAD.get_or_init(|| {
        let bytes = std::fs::read(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/head.sinew")).unwrap();
        Arc::new(Head::new(Arc::new(Asset::parse(&bytes).unwrap()), &[]))
    })
    .clone()
}

fn scene() -> Scene {
    Scene::parse(include_str!("../../../scenes/hello.json")).unwrap()
}

fn dist(a: [f32; 3], b: [f32; 3]) -> f32 {
    (0..3).map(|k| (a[k] - b[k]).powi(2)).sum::<f32>().sqrt()
}

#[test]
fn t1_rig_matches_metas_model_within_a_hundredth_of_a_millimetre() {
    let fixture = Bundle::parse(include_bytes!("fixtures/mhr_reference.sinew")).unwrap();
    let (ident, expr) = (fixture.f32("identity").unwrap(), fixture.f32("expression").unwrap());
    let (pose, want) = (fixture.f32("pose").unwrap(), fixture.f32("vertices").unwrap());
    let asset = head().asset.clone();
    let n = asset.mhr_vertices;
    for case in 0..6 {
        let h = Head::new(asset.clone(), &ident[case * 45..][..45]);
        let mut g = Geometry::default();
        h.evaluate(
            expr[case * 72..][..72].try_into().unwrap(),
            pose[case * 6..][..6].try_into().unwrap(),
            &mut g,
        );
        let worst = (0..n)
            .map(|v| dist(g.positions[v], want[(case * n + v) * 3..][..3].try_into().unwrap()))
            .fold(0.0, f32::max);
        println!("case {case}: worst error {:.5} mm", worst * 10.0);
        assert!(worst < 0.001, "case {case}: {worst} cm");
    }
}

#[test]
fn t2_every_muscle_drives_known_shapes_and_mirrors() {
    let asset = head().asset.clone();
    for (id, name) in muscles::names().enumerate() {
        let mut start = Activations::default();
        if name.starts_with("orbicularis_oris_closing") {
            start.set("digastric", 1.0).unwrap(); // closing the lips only shows against an open jaw
        }
        let before = muscles::shape_weights(&start, &asset.expressions);
        let mut a = start;
        a.0[id] = 1.0;
        let w = muscles::shape_weights(&a, &asset.expressions);
        assert!(w.iter().all(|x| (0.0..=1.0).contains(x)), "{name} leaves 0..1");
        if name == "masseter" {
            assert!(w[asset.expression("jawDrop").unwrap()] == 0.0);
            continue;
        }
        assert!(w != before, "{name} does nothing");
        if let Some(base) = name.strip_suffix("_L") {
            let mut b = start;
            b.0[muscles::index(&format!("{base}_R")).unwrap()] = 1.0;
            let m = muscles::shape_weights(&b, &asset.expressions);
            assert_eq!(w.iter().sum::<f32>(), m.iter().sum::<f32>(), "{base} is lopsided");
        }
    }
}

#[test]
fn t2_antagonists_oppose() {
    let ex = head().asset.expressions.clone();
    let at = |n: &str| ex.iter().position(|e| e == n).unwrap();
    let mut a = Activations::default();
    a.set("digastric", 1.0).unwrap();
    assert_eq!(muscles::shape_weights(&a, &ex)[at("jawDrop")], 1.0);
    a.set("masseter", 0.6).unwrap();
    assert!((muscles::shape_weights(&a, &ex)[at("jawDrop")] - 0.4).abs() < 1e-6);
    a.set("levator_palpebrae", 1.0).unwrap();
    a.set("orbicularis_oculi_palpebral", 1.0).unwrap();
    assert_eq!(muscles::shape_weights(&a, &ex)[at("upperLidRaiser_L")], 0.0);
}

#[test]
fn t2_closing_the_lips_never_pushes_them_through_each_other() {
    /// Generated mouth lining, from the region table in tools/convert.py. It starts with the lip rim.
    const CAVITY: u32 = 5;
    let h = head();
    let a = &h.asset;
    let jaw = a.expression("jawDrop").unwrap();
    let first = a.region.iter().position(|r| *r == CAVITY).unwrap();
    let mut open = h.neutral.clone();
    a.shapes.add(a.identity_count + jaw, 1.0, &mut open);
    // The rim at the midline: the upper lip stays when the jaw drops and the lower one follows it.
    let drop = |i: &usize| h.neutral[*i][1] - open[*i][1];
    let rim = (first..first + 80).filter(|i| h.neutral[*i][0].abs() < 0.45 && h.neutral[*i][2] > 11.0);
    let (upper, lower) = (
        rim.clone().min_by(|x, y| drop(x).total_cmp(&drop(y))).unwrap(),
        rim.max_by(|x, y| drop(x).total_cmp(&drop(y))).unwrap(),
    );
    let gap = |digastric: f32, closing: f32| {
        let mut act = Activations::default();
        act.set("digastric", digastric).unwrap();
        act.set("orbicularis_oris_closing", closing).unwrap();
        let mut g = Geometry::default();
        h.evaluate(&muscles::shape_weights(&act, &a.expressions), &[0.0; 6], &mut g);
        g.positions[upper][1] - g.positions[lower][1]
    };
    let rest = gap(0.0, 0.0);
    assert!(gap(0.6, 0.0) > rest + 1.0, "the jaw must open the mouth");
    assert!(gap(0.6, 0.6) < gap(0.6, 0.0) - 1.0, "closing must work against an open jaw");
    for jaw in [0.0, 0.2, 0.5, 1.0] {
        for closing in [0.3, 0.75, 1.0] {
            let g = gap(jaw, closing);
            assert!(g > rest - 0.1, "jaw {jaw}, closing {closing}: gap {g:.2} cm, at rest {rest:.2}");
        }
    }
}

#[test]
fn t3_activation_rises_in_15_ms_and_falls_in_50() {
    let step = |from: f32, to: f32, seconds: f32| {
        let n = (seconds / 0.0001).round() as usize;
        (0..n).fold(from, |a, _| muscles::activate(a, to, 0.0001))
    };
    assert!((step(0.0, 1.0, 0.015) - 0.632).abs() < 0.01);
    assert!((step(1.0, 0.0, 0.050) - 0.368).abs() < 0.01);
}

#[test]
fn t4_seeking_equals_playing() {
    let (h, s) = (head(), scene());
    let take = Take::bake(h.clone(), &s, Profile::LIVE).unwrap();
    for n in [170usize, 3, 190] {
        let mut sim = Sim::new(h.clone(), &s.hair, Profile::LIVE);
        sim.preroll(&s.controls(0.0));
        for tick in 1..=n * s.ticks_per_frame() {
            sim.step(&s.controls(tick as f32 * DT));
        }
        assert!(take.frame(n) == *sim.frame(), "frame {n} differs");
    }
}

#[test]
fn t5_hair_roots_never_leave_the_scalp() {
    let (h, s) = (head(), scene());
    let take = Take::bake(h, &s, Profile::LIVE).unwrap();
    let mut moved = 0.0f32;
    let first = take.frame(0).geometry.positions;
    for n in (0..take.len()).step_by(9) {
        let f = take.frame(n);
        let p = &f.geometry.positions;
        for strand in take.hair.strands.iter().step_by(37) {
            let mut want = [0.0f32; 3];
            for k in 0..3 {
                for c in 0..3 {
                    want[c] += p[strand.tri[k] as usize][c] * strand.bary[k];
                }
            }
            assert_eq!(take.hair.strand_point(strand, 0, &f), want, "frame {n}");
            moved = moved.max(dist(p[strand.tri[0] as usize], first[strand.tri[0] as usize]));
        }
    }
    assert!(moved > 2.0, "the scene barely moved the head, so this proved nothing");
}

#[test]
fn a_bare_head_keeps_only_its_lashes() {
    let take = Take::bake(head(), &scene(), Profile::LIVE).unwrap();
    let count = |kind| take.hair.strands.iter().filter(|s| s.kind == kind).count();
    let lashes = take.hair.strands.iter().filter(|s| s.is_lash()).count();
    assert!(lashes > 100, "only {lashes} lashes");
    assert!(lashes < count(Kind::Fixed), "brows were counted as lashes");
    assert!(take.hair.strands.iter().all(|s| !s.is_lash() || s.kind == Kind::Fixed));
}

#[test]
fn t6_hair_is_stable_inextensible_and_outside_the_head() {
    let (h, s) = (head(), scene());
    let mut sim = Sim::new(h, &s.hair, Profile::LIVE);
    sim.preroll(&s.controls(0.0));
    let (mut stretch, mut deep) = (0.0f32, 0.0f32);
    for tick in 1..=(s.duration / DT) as usize {
        sim.step(&s.controls(tick as f32 * DT));
        let (st, d) = sim.hair_health();
        assert!(st.is_finite() && d.is_finite());
        stretch = stretch.max(st);
        deep = deep.max(d);
    }
    println!("max stretch {:.3}%, max depth {:.3} mm", stretch * 100.0, deep * 10.0);
    assert!(stretch < 0.02, "stretch {stretch}");
    assert!(deep < 0.1, "depth {deep} cm");
}

#[test]
fn t7_rod_sags_like_an_euler_bernoulli_beam() {
    let p = RodParams::HUMAN_HAIR;
    let (length, n) = (3.0f32, 13);
    let line: Vec<[f32; 3]> = (0..n).map(|i| [length * i as f32 / (n - 1) as f32, 0.0, 0.0]).collect();
    let mut rod = Rod::new(&line, p);
    for _ in 0..4 * 240 {
        rod.substep(DT / 2.0, 20.0);
    }
    let ei = p.youngs * std::f32::consts::PI * p.radius.powi(4) / 4.0;
    let load = p.density * std::f32::consts::PI * p.radius.powi(2) * 981.0;
    // Curvature lives at the nodes, so the clamp acts at the middle of the rigid first segment.
    let free = length * (1.0 - 0.5 / (n - 1) as f32);
    let want = load * free.powi(4) / (8.0 * ei);
    let got = -rod.nodes()[n - 1][1];
    println!("tip sag {got:.4} cm, beam theory {want:.4} cm ({:+.1}%)", (got / want - 1.0) * 100.0);
    assert!((got / want - 1.0).abs() < 0.05);
}

#[test]
fn t8_video_and_live_profiles_share_one_face() {
    let (h, s) = (head(), scene());
    let (mut a, mut b) = (Sim::new(h.clone(), &s.hair, Profile::LIVE), Sim::new(h, &s.hair, Profile::VIDEO));
    for tick in 0..300 {
        let c = s.controls(tick as f32 * DT);
        a.step(&c);
        b.step(&c);
    }
    assert!(a.frame().geometry == b.frame().geometry);
    assert!(a.frame().guides.len() < b.frame().guides.len());
}

#[test]
fn unknown_names_and_bad_timing_are_rejected() {
    let e =
        Scene::parse(r#"{"version":1,"fps":30,"duration":1,"muscles":{"zygomaticus":[[0,1]]}}"#).unwrap_err();
    assert!(e.to_string().contains("zygomaticus_major"), "{e}");
    assert!(Scene::parse(r#"{"version":1,"fps":25,"duration":1}"#).is_err(), "25 fps does not divide 120");
    assert!(Scene::parse(r#"{"version":1,"fps":30,"duration":-1}"#).is_err());
    assert!(Controls::default().merge_json(r#"{"muscles":{"masseter":2e99}}"#).is_err());
    assert!(Asset::parse(b"SNEWgarbage").is_err());
    assert!(Asset::parse(&[]).is_err());
}

#[test]
fn live_character_survives_stalls_and_bad_messages() {
    let mut live = sinew_core::live::Live::new(head(), &Default::default());
    assert_eq!(live.advance(1.0 / 60.0), 2);
    assert!(live.advance(30.0) <= 12, "a long stall must not trigger a long catch-up");
    let before = live.frame().clone();
    assert!(live.control("{\"head\":[1e9,0]}").is_err());
    assert!(live.control("not json").is_err());
    live.control(r#"{"muscles":{"digastric":1},"head":[400,0,0]}"#).unwrap();
    for _ in 0..90 {
        live.advance(1.0 / 60.0);
    }
    assert!(*live.frame() != before);
    assert!(live.frame().geometry.positions.iter().flatten().all(|x| x.is_finite()));
}

#[test]
fn other_frame_rates_show_the_same_motion() {
    let (h, mut s) = (head(), scene());
    s.duration = 6.0;
    let native = Take::bake(h.clone(), &s, Profile::LIVE).unwrap();
    let model = Take::bake_at(h, &s, Profile::LIVE, 16).unwrap();
    assert_eq!(model.len(), 96);
    // Whole half-seconds land on the same tick at 30 and 16 fps.
    for half in [1usize, 5, 11] {
        assert!(native.frame(half * 15) == model.frame(half * 8), "at {} s", half as f32 / 2.0);
    }
}
