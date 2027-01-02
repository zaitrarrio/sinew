//! Acceptance tests B1 to B8 and B10 to B17 from docs/TDD-003-body.md.
use std::{
    collections::HashMap,
    sync::{Arc, OnceLock},
};

use sinew_core::{
    asset::{Asset, Bundle, region},
    body::{self, Pose, Posture},
    build::{Build, PARTS},
    control::Scene,
    head::{Geometry, Head},
    math::{V3, cross, dot, len, norm, sub},
    prop,
    sim::{DT, Profile, Sim, Take},
};

const BYTES: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/body.sinew");

fn person() -> Arc<Head> {
    static PERSON: OnceLock<Arc<Head>> = OnceLock::new();
    PERSON
        .get_or_init(|| {
            let bytes = std::fs::read(BYTES).unwrap();
            Arc::new(Head::new(Arc::new(Asset::parse(&bytes).unwrap()), &[]))
        })
        .clone()
}

fn asset() -> Asset {
    Asset::parse(&std::fs::read(BYTES).unwrap()).unwrap()
}

/// A scene of one second with a body, and with these fields besides.
fn scene(fields: &str) -> Scene {
    Scene::parse(&format!(r#"{{"version":1,"fps":30,"duration":1,"body":{{}}{fields}}}"#)).unwrap()
}

/// Someone with these bones and this flesh.
fn built(build: &Build, identity: &[f32]) -> Head {
    let build = serde_json::to_string(build).unwrap();
    Head::cast(asset(), &scene(&format!(r#","build":{build},"identity":{identity:?}"#))).unwrap()
}

fn man() -> Scene {
    Scene::parse(include_str!("../../../scenes/man.json")).unwrap()
}

/// A person in a posture given as `(channel, value)` pairs on top of the standing one.
fn posture(h: &Head, set: &[(&str, f32)]) -> (Pose, Geometry) {
    let (mut p, mut g) = (Posture::default(), Geometry::default());
    for (name, v) in set {
        p.set(name, *v).unwrap();
    }
    let pose = h.asset.body.as_ref().unwrap().rig.pose(&p, [0.0; 6]);
    h.evaluate(&[0.0; 72], &pose, &mut g);
    (pose, g)
}

/// The average person in a posture.
fn posed(set: &[(&str, f32)]) -> Geometry {
    posture(&person(), set).1
}

/// Vertices of the bind pose that satisfy a test, as indices.
fn pick(f: impl Fn(u32, V3) -> bool) -> Vec<usize> {
    let a = &person().asset;
    (0..a.base.len()).filter(|i| f(a.region[*i], a.base[*i])).collect()
}

fn centre(g: &Geometry, of: &[usize]) -> V3 {
    let sum = of.iter().fold([0.0; 3], |s, i| std::array::from_fn(|k| s[k] + g.positions[*i][k]));
    sum.map(|x| x / of.len() as f32)
}

fn left_hand() -> Vec<usize> {
    pick(|r, p| r == region::SKIN && p[0] > 50.0)
}

fn sole(left: bool) -> Vec<usize> {
    pick(|r, p| r == region::SOLE && (p[0] > 0.0) == left)
}

#[test]
fn b1_body_matches_metas_model_within_a_hundredth_of_a_millimetre() {
    let fixture = Bundle::parse(include_bytes!("fixtures/mhr_body.sinew")).unwrap();
    let (ident, expr) = (fixture.f32("identity").unwrap(), fixture.f32("expression").unwrap());
    let (pose, want) = (fixture.f32("pose").unwrap(), fixture.f32("vertices").unwrap());
    let (index, grown) = (fixture.u32("index").unwrap(), fixture.f32("build").unwrap());
    let angles = pose.len() / 6;
    assert_eq!(angles, person().asset.pose_names.len());
    for case in 0..6 {
        let mut asset = asset();
        asset.worn.clear(); // cloth stands off the skin; without that it must lie exactly on it
        let build: Build =
            (PARTS.iter().zip(&grown[case * PARTS.len()..])).map(|(p, v)| (p.0.to_string(), *v)).collect();
        let build = serde_json::to_string(&build).unwrap();
        let scene = scene(&format!(r#","build":{build},"identity":{:?}"#, &ident[case * 45..][..45]));
        let h = Head::cast(asset, &scene).unwrap();
        let mut g = Geometry::default();
        h.evaluate(
            expr[case * 72..][..72].try_into().unwrap(),
            &pose[case * angles..][..angles].into(),
            &mut g,
        );
        let worst = index
            .iter()
            .zip(want.as_chunks::<3>().0[case * index.len()..].iter())
            .map(|(i, w)| len(sub(g.positions[*i as usize], *w)))
            .fold(0.0, f32::max);
        println!("case {case}: worst error {:.5} mm", worst * 10.0);
        assert!(worst < 0.001, "case {case}: {worst} cm");
    }
}

#[test]
fn b2_channels_move_the_body_the_way_they_say() {
    let hand = left_hand();
    let chest = pick(|r, p| r == region::SWEATER && p[1] > 125.0 && p[0].abs() < 8.0 && p[2] > 5.0);
    let head = pick(|r, p| r == region::SKIN && p[1] > 160.0);
    let foot = sole(true);
    let rest = posed(&[]);
    let moved = |set: &[(&str, f32)], of: &[usize]| sub(centre(&posed(set), of), centre(&rest, of));

    assert!(moved(&[("move_left", 50.0)], &head)[0] > 49.9);
    assert!(moved(&[("move_forward", 50.0)], &foot)[2] > 49.9);
    assert!(moved(&[("turn", 90.0)], &hand)[2] < -20.0, "turning left takes the left hand back");
    assert!(moved(&[("arm_out_L", 90.0)], &hand)[0] > 40.0);
    assert!(moved(&[("arm_forward_L", 90.0)], &hand)[2] > 40.0);
    assert!(moved(&[("elbow_bend_L", 90.0)], &hand)[2] > 15.0);
    assert!(moved(&[("shoulder_up_L", 20.0)], &hand)[1] > 3.0);
    assert!(moved(&[("spine_bend", 30.0)], &head)[2] > 15.0);
    assert!(moved(&[("spine_lean", 20.0)], &head)[0] < -10.0, "as `head.lean`: toward their right");
    assert!(moved(&[("spine_twist", 40.0)], &chest)[0] > 5.0);
    assert!(moved(&[("pelvis_bend", 30.0)], &head)[2] > 20.0);
    assert!(moved(&[("weight", 1.0)], &head)[0] > 2.0);
    let air = moved(&[("breath", 1.0)], &chest);
    assert!(air[2] > 0.3 && air[1] > 0.1, "{air:?}");
    assert!(moved(&[("foot_up_L", 20.0)], &foot)[1] > 19.0);
    assert!(moved(&[("foot_out_L", 10.0)], &foot)[0] > 9.9);
    assert!(moved(&[("leg_free_L", 1.0), ("hip_forward_L", 90.0), ("knee_bend_L", 90.0)], &foot)[1] > 30.0);

    // A straight arm held out is a straight line from shoulder to hand, level with the floor.
    let t =
        posed(&[("arm_out_L", 90.0), ("arm_forward_L", 0.0), ("elbow_bend_L", 4.0), ("wrist_bend_L", 0.0)]);
    let (elbow, hand) =
        (centre(&t, &pick(|r, p| r == region::SWEATER && (p[0] - 34.8).abs() < 2.0)), centre(&t, &hand));
    assert!(norm(sub(hand, elbow))[0] > 0.97, "{hand:?} from {elbow:?}");
}

#[test]
fn b3_planted_feet_stay_where_they_stand() {
    let cases: [&[(&str, f32)]; 8] = [
        &[("weight", 1.0)],
        &[("weight", -1.0), ("pelvis_forward", 6.0)],
        &[("pelvis_up", -45.0), ("pelvis_bend", 50.0)],
        &[("pelvis_up", 3.0), ("pelvis_left", 14.0)],
        &[("pelvis_twist", 35.0), ("pelvis_lean", 12.0), ("pelvis_up", -10.0)],
        &[("foot_forward_L", 45.0), ("foot_out_R", 25.0), ("pelvis_forward", 14.0)],
        &[("spine_bend", 60.0), ("arm_forward", 120.0), ("breath", 1.0)],
        &[("foot_turn_out", 40.0), ("pelvis_up", -25.0)],
    ];
    let floor = person().asset.body.as_ref().unwrap().floor;
    for left in [true, false] {
        let of = sole(left);
        for case in cases {
            // Compare against the same feet placed with the hips at rest.
            let feet: Vec<(&str, f32)> = case.iter().copied().filter(|c| c.0.starts_with("foot")).collect();
            let (a, b) = (posed(&feet), posed(case));
            let slip = of.iter().map(|i| len(sub(a.positions[*i], b.positions[*i]))).fold(0.0, f32::max);
            let low = of.iter().map(|i| b.positions[*i][1]).fold(f32::MAX, f32::min);
            println!(
                "{case:?}: slip {:.4} mm, lowest point {:.3} cm off the floor",
                slip * 10.0,
                low - floor
            );
            assert!(slip < 0.01, "{case:?}: the foot slipped {slip} cm");
            assert!((low - floor).abs() < 0.05, "{case:?}: {low} against a floor at {floor}");
        }
    }
}

#[test]
fn b3_every_identity_stands_on_the_floor() {
    let a = person().asset.clone();
    let identity: Vec<f32> = (0..45).map(|i| if i % 2 == 0 { 1.5 } else { -1.5 }).collect();
    let h = Head::new(a.clone(), &identity);
    let body = a.body.as_ref().unwrap();
    let mut g = Geometry::default();
    h.evaluate(&[0.0; 72], &body.rig.pose(&Posture::default(), [0.0; 6]), &mut g);
    for left in [true, false] {
        let low = sole(left).iter().map(|i| g.positions[*i][1]).fold(f32::MAX, f32::min);
        assert!((low - body.floor).abs() < 0.05, "{low} against a floor at {}", body.floor);
    }
}

#[test]
fn b4_left_and_right_mirror() {
    let (l, r) = (left_hand(), pick(|r, p| r == region::SKIN && p[0] < -50.0));
    let (fl, fr) = (sole(true), sole(false));
    let set = [("arm_out", 40.0), ("arm_forward", 35.0), ("elbow_bend", 80.0), ("foot_turn_out", 20.0)];
    let g = posed(&set);
    for (a, b) in [(centre(&g, &l), centre(&g, &r)), (centre(&g, &fl), centre(&g, &fr))] {
        assert!(len(sub([-a[0], a[1], a[2]], b)) < 0.05, "{a:?} against {b:?}");
    }
    let (one, other) = (posed(&[("weight", 0.8)]), posed(&[("weight", -0.8)]));
    let (a, b) = (centre(&one, &l), centre(&other, &r));
    assert!(len(sub([-a[0], a[1], a[2]], b)) < 0.05, "{a:?} against {b:?}");
}

#[test]
fn b5_the_standing_pose_is_a_person_at_ease() {
    let g = posed(&[]);
    let (hand, foot) = (centre(&g, &left_hand()), centre(&g, &sole(true)));
    let head = centre(&g, &pick(|r, p| r == region::SKIN && p[1] > 160.0));
    println!("hand {hand:?}, foot {foot:?}, head {head:?}");
    assert!(hand[1] < 85.0 && (18.0..34.0).contains(&hand[0]), "the arm should hang by the side: {hand:?}");
    assert!((8.0..15.0).contains(&foot[0]), "feet about as wide as the hips: {foot:?}");
    assert!(head[0].abs() < 0.1, "the head should be over the middle");
    // Hands must not sink into the legs.
    let body = pick(|r, p| r == region::TROUSERS && p[0] > 3.0 && (60.0..95.0).contains(&p[1]));
    let gap = left_hand()
        .iter()
        .flat_map(|h| body.iter().map(move |b| (*h, *b)))
        .map(|(h, b)| {
            let d = sub(g.positions[h], g.positions[b]);
            if dot(d, g.normals[b]) > 0.0 { len(d) } else { -len(d) }
        })
        .min_by(|a, b| a.abs().total_cmp(&b.abs()))
        .unwrap();
    assert!(gap > 0.3, "hand to trousers: {gap} cm");
}

#[test]
fn b6_the_person_is_always_dressed() {
    let a = &person().asset;
    for (i, p) in a.base.iter().enumerate().filter(|(i, _)| a.region[*i] == region::SKIN) {
        let (neck, hand) = (p[1] > 138.0, p[0].abs() > 46.0);
        assert!(neck || hand, "bare skin at {p:?} (vertex {i})");
    }
    for kind in [region::SWEATER, region::TROUSERS, region::SHOE, region::SOLE] {
        assert!(a.region.contains(&kind), "nothing wears region {kind}");
    }
}

#[test]
fn b7_scenes_drive_the_body() {
    let parse = |body: &str| {
        Scene::parse(&format!(r#"{{"version":1,"fps":30,"duration":1,"hair":{{"top":3}},"body":{body}}}"#))
    };
    let e = parse(r#"{"elbow":[[0,1]]}"#).unwrap_err().to_string();
    assert!(e.contains("elbow_bend") && e.contains("pelvis_left"), "{e}");
    assert!(parse(r#"{"elbow_bend":[[1,0],[0,1]]}"#).is_err(), "key times must increase");

    // The side's own track wins, limits hold, and what is not keyed stays at rest.
    let s = parse(r#"{"elbow_bend":[[0,40]],"elbow_bend_L":[[0,90]],"arm_out":[[0,500]]}"#).unwrap();
    let mut want = Posture::default();
    for (name, v) in [("elbow_bend_R", 40.0), ("elbow_bend_L", 90.0), ("arm_out", 150.0)] {
        want.set(name, v).unwrap();
    }
    assert_eq!(s.controls(0.5).body, want);

    // Any frame can be read in any order, as for the head (T4).
    let s = parse(r#"{"weight":[[0,0],[0.5,1]],"turn":[[0,0],[1,40]],"arm_forward_L":[[0,0],[0.6,80]]}"#)
        .unwrap();
    let take = Take::bake(person(), &s, Profile::LIVE).unwrap();
    for n in [25usize, 4] {
        let mut sim = Sim::new(person(), &s.hair, Profile::LIVE);
        sim.preroll(&s.controls(0.0));
        for tick in 1..=n * s.ticks_per_frame() {
            sim.step(&s.controls(tick as f32 * DT));
        }
        assert!(take.frame(n) == *sim.frame(), "frame {n} differs");
    }

    let head = std::fs::read(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/head.sinew")).unwrap();
    let head = Arc::new(Head::new(Arc::new(Asset::parse(&head).unwrap()), &[]));
    assert!(Take::bake(head, &s, Profile::LIVE).is_err_and(|e| e.to_string().contains("body.sinew")));
}

#[test]
fn b8_channels_are_named_once_and_rest_within_limits() {
    let all: Vec<_> = body::channels().collect();
    assert_eq!(all.len(), body::COUNT);
    for (slot, (name, c)) in all.iter().enumerate() {
        assert_eq!(body::resolve(name).unwrap(), [slot], "{name}");
        assert!(c.min <= c.rest && c.rest <= c.max, "{name}");
        assert_eq!(Posture::default().0[slot], c.rest, "{name}");
        // Every channel at both ends must leave a finite body.
        for v in [c.min, c.max] {
            let g = posed(&[(name, v)]);
            assert!(g.positions.iter().flatten().all(|x| x.is_finite()), "{name} at {v}");
        }
    }
    assert_eq!(Pose::default().place, None);
}

/// Someone with a key in one hand.
fn holder(hand: &str, build: &Build, identity: &[f32]) -> Head {
    let build = serde_json::to_string(build).unwrap();
    let fields = format!(r#","build":{build},"identity":{identity:?},"holds":{{"{hand}":"key"}}"#);
    Head::cast(asset(), &scene(&fields)).unwrap()
}

/// The key's vertices, the way out of the palm, and the triangles of the hand's skin.
fn grip(h: &Head, g: &Geometry, left: bool) -> (Vec<V3>, V3, Vec<[V3; 3]>) {
    let a = &h.asset;
    let first = a.region.iter().position(|r| *r == region::METAL).unwrap();
    let level = |over: bool| {
        let of: Vec<usize> = (prop::key().points.iter().enumerate())
            .filter(|(_, p)| if over { p[2] > 0.09 } else { p[2] < -0.09 })
            .map(|(i, _)| first + i)
            .collect();
        centre(g, &of)
    };
    let hand = a.faces.iter().filter(|f| {
        f.iter().all(|i| {
            let (i, x) = (*i as usize, a.base[*i as usize][0]);
            a.region[i] == region::SKIN && if left { x > 46.0 } else { x < -46.0 }
        })
    });
    let hand = hand.map(|f| f.map(|i| g.positions[i as usize])).collect();
    (g.positions[first..].to_vec(), norm(sub(level(true), level(false))), hand)
}

/// Where a line from `p` along `d` crosses triangles, and whether each crossing faces `d`.
fn crossings<'a>(p: V3, d: V3, faces: &'a [[V3; 3]]) -> impl Iterator<Item = (f32, bool)> + 'a {
    faces.iter().filter_map(move |[a, b, c]| {
        let (ab, ac, n) = (sub(*b, *a), sub(*c, *a), cross(sub(*b, *a), sub(*c, *a)));
        let (q, along) = (cross(d, ac), dot(ab, cross(d, ac)));
        let s = sub(p, *a);
        let (u, v) = (dot(s, q) / along, dot(d, cross(s, ab)) / along);
        (u >= 0.0 && v >= 0.0 && u + v <= 1.0).then(|| (dot(ac, cross(s, ab)) / along, dot(n, d) > 0.0))
    })
}

const OPEN: [(&str, f32); 3] = [("index_curl", 0.06), ("fingers_curl", 0.08), ("thumb_curl", 0.05)];

fn held(h: &Head, set: &[(&str, f32)]) -> Geometry {
    let mut p = Posture::default();
    for (name, v) in set {
        p.set(name, *v).unwrap();
    }
    let mut g = Geometry::default();
    h.evaluate(&[0.0; 72], &h.asset.body.as_ref().unwrap().rig.pose(&p, [0.0; 6]), &mut g);
    g
}

#[test]
fn the_key_is_a_closed_solid() {
    let key = prop::key();
    let mut edges = HashMap::new();
    let mut volume = 0.0;
    for [a, b, c] in &key.faces {
        for e in [(*a, *b), (*b, *c), (*c, *a)] {
            *edges.entry(e).or_insert(0) += 1;
        }
        let [a, b, c] = [a, b, c].map(|i| key.points[*i as usize]);
        volume += dot(a, cross(b, c)) / 6.0;
    }
    assert!(edges.iter().all(|((a, b), n)| *n == 1 && edges.get(&(*b, *a)) == Some(&1)));
    println!("{} vertices, {volume:.2} cm3", key.points.len());
    assert!((0.5..2.0).contains(&volume), "a key is about a cubic centimetre, facing outward: {volume}");
    let (low, high) = key.points.iter().fold((f32::MAX, f32::MIN), |(a, b), p| (a.min(p[0]), b.max(p[0])));
    assert!((high - low - 6.0).abs() < 0.01);
}

#[test]
fn b10_a_held_key_lies_in_the_palm() {
    let strange: Vec<f32> = (0..45).map(|i| if i % 2 == 0 { 1.0 } else { -1.0 }).collect();
    let opposite: Vec<f32> = strange.iter().map(|x| -x).collect();
    let arms: [&[(&str, f32)]; 3] = [
        &[],
        &[("arm_forward", 60.0), ("elbow_bend", 60.0), ("forearm_turn_in", -85.0)],
        &[("arm_out", 90.0)],
    ];
    let (usual, man) = (Build::new(), man());
    for (hand, build, identity) in [
        ("L", &usual, &[][..]),
        ("R", &usual, &[]),
        ("R", &usual, &strange),
        ("R", &usual, &opposite),
        ("R", &man.build, &man.identity),
    ] {
        let h = holder(hand, build, identity);
        for arm in arms {
            let g = held(&h, &[&OPEN, arm].concat());
            let (key, up, skin) = grip(&h, &g, hand == "L");
            // Height over the skin of the palm, or of a finger, that faces the key.
            let gap = key
                .iter()
                .filter_map(|p| {
                    crossings(*p, up, &skin)
                        .filter(|c| c.1)
                        .map(|c| -c.0)
                        .min_by(|a, b| a.abs().total_cmp(&b.abs()))
                })
                .fold(f32::MAX, f32::min);
            println!("{hand} {arm:?}: {:.2} mm over the skin", gap * 10.0);
            assert!((-0.02..0.2).contains(&gap), "{hand} {arm:?}: {gap} cm");
        }
    }
}

#[test]
fn b11_a_fist_hides_the_key() {
    for hand in ["L", "R"] {
        let h = holder(hand, &Build::new(), &[]);
        let hidden = |set: &[(&str, f32)]| {
            let (key, up, skin) = grip(&h, &held(&h, set), hand == "L");
            let under = key.iter().filter(|p| crossings(**p, up, &skin).any(|c| c.0 > 0.0)).count();
            under as f32 / key.len() as f32
        };
        let (open, closed) =
            (hidden(&OPEN), hidden(&[("index_curl", 1.0), ("fingers_curl", 1.0), ("thumb_curl", 1.0)]));
        println!("{hand}: {:.0}% behind an open hand, {:.0}% behind a fist", open * 100.0, closed * 100.0);
        assert!(open < 0.02 && closed > 0.7);
    }
}

#[test]
fn b12_held_things_are_checked() {
    let parse = |holds: &str| {
        Scene::parse(&format!(r#"{{"version":1,"fps":30,"duration":1,"body":{{}},"holds":{holds}}}"#))
            .unwrap()
    };
    let refused = |holds: &str| Head::cast(asset(), &parse(holds)).err().unwrap().to_string();
    assert!(refused(r#"{"R":"sword"}"#).contains("no `sword`; a hand can hold key"));
    assert!(refused(r#"{"left":"key"}"#).contains("`L` or `R`, not `left`"));
    let e = Scene::parse(r#"{"version":1,"fps":30,"duration":1,"holds":{"R":"key"}}"#).unwrap_err();
    assert!(e.to_string().contains("a head has no hands"), "{e}");
    // Someone who was made without the key cannot play its scene.
    let e = Take::bake(person(), &parse(r#"{"R":"key"}"#), Profile::LIVE).err().unwrap();
    assert!(e.to_string().contains("does not hold"), "{e}");

    // Without anything held, the mesh is the asset's own; with it, the person's own part does not move.
    let bare = Head::cast(asset(), &parse("{}")).unwrap();
    assert_eq!(bare.asset.base.len(), person().asset.base.len());
    let (a, b) = (held(&bare, &OPEN), held(&holder("R", &Build::new(), &[]), &OPEN));
    assert!(a.positions == b.positions[..a.positions.len()] && a.normals == b.normals[..a.normals.len()]);
}

/// Every part at both of its limits, and the man.
fn everyone() -> Vec<(String, Build, Vec<f32>)> {
    let alone = PARTS.iter().flat_map(|(part, least, most)| [(part, *least), (part, *most)]);
    let mut all: Vec<_> = alone
        .map(|(part, by)| (format!("{part} {by:+}"), Build::from([(part.to_string(), by)]), vec![]))
        .collect();
    let man = man();
    all.push(("the man".into(), man.build, man.identity));
    all
}

#[test]
fn b13_every_build_stands() {
    let bends = |h: &Head, set: &[(&str, f32)]| {
        let (pose, g) = posture(h, set);
        let knees = ["l_knee_bend", "r_knee_bend"]
            .map(|n| pose.angles[h.asset.pose_names.iter().position(|p| p == n).unwrap()].to_degrees());
        (knees, g)
    };
    let usual = bends(&person(), &[]).0;
    for (who, build, identity) in everyone() {
        let h = built(&build, &identity);
        let floor = h.asset.body.as_ref().unwrap().floor;
        let (knees, _) = bends(&h, &[]);
        for (a, b) in knees.iter().zip(usual) {
            assert!(
                (a - b).abs() < 1.0,
                "{who}: the knees bend by {knees:?}, and the average person's by {usual:?}"
            );
        }
        for set in [&[][..], &[("weight", 1.0)], &[("pelvis_up", -25.0), ("foot_forward_L", 20.0)]] {
            let (_, g) = bends(&h, set);
            for left in [true, false] {
                let low = sole(left).iter().map(|i| g.positions[*i][1]).fold(f32::MAX, f32::min);
                assert!((low - floor).abs() < 0.05, "{who}, {set:?}: {low} against a floor at {floor}");
            }
        }
    }
}

#[test]
fn b14_a_build_changes_what_it_names() {
    let bones = |a: &Asset| {
        let (at, joints) = (a.built(), &a.body.as_ref().unwrap().joints);
        let between = |from: usize, to: usize| len(sub(at[to].t, at[from].t));
        let limb = |from: &str, to: &str| between(joints[from], joints[to]);
        // Along the joints from the head down to the hips, the first of which are the neck's.
        let mut spine = vec![a.head_joint];
        while let Some(next) = a.joints[*spine.last().unwrap()].parent {
            spine.push(next);
            if next == joints["root"] {
                break;
            }
        }
        let along = |s: &[usize]| s.windows(2).map(|w| between(w[0], w[1])).sum::<f32>();
        [
            ("shoulders", 2.0 * at[joints["l_uparm"]].t[0]),
            ("hips", 2.0 * at[joints["l_upleg"]].t[0]),
            ("torso", along(&spine[1..])),
            ("neck", along(&spine[..2])),
            ("upper_arms", limb("l_uparm", "l_lowarm")),
            ("forearms", limb("l_lowarm", "l_wrist")),
            ("thighs", limb("l_upleg", "l_lowleg")),
            ("shins", limb("l_lowleg", "l_foot")),
            ("hands", 17.8 * at[joints["l_wrist"]].s),
        ]
    };
    let usual = bones(&person().asset);
    for (part, least, most) in PARTS {
        for by in [least, most] {
            let h = built(&Build::from([(part.to_string(), by)]), &[]);
            for ((name, was), (_, is)) in usual.iter().zip(bones(&h.asset)) {
                let want = if *name == part { by } else { 0.0 };
                // A spine is curved, and grows along the curve rather than from joint to joint.
                let near = if *name == part && part == "torso" { 0.05 * by.abs() } else { 0.01 };
                assert!((is - was - want).abs() < near, "{part} {by:+}: {name} went from {was} to {is} cm");
            }
        }
    }

    // A key is as long in a large hand as in a small one.
    let long = |by: f32| {
        let h = holder("R", &Build::from([("hands".into(), by)]), &[]);
        let key = grip(&h, &held(&h, &OPEN), false).0;
        key.iter().flat_map(|a| key.iter().map(|b| len(sub(*a, *b)))).fold(0.0, f32::max)
    };
    let (small, usual, large) = (long(-4.0), long(0.0), long(4.0));
    assert!((small - usual).abs() < 0.01 && (large - usual).abs() < 0.01, "{small}, {usual}, {large} cm");
}

#[test]
fn b15_the_man_is_a_mans_size() {
    let mut asset = asset();
    asset.worn.clear(); // people are measured without cloth
    let h = Head::cast(asset, &man()).unwrap();
    let of = |g: &Geometry, kind: u32| -> Vec<V3> {
        g.positions.iter().zip(&h.asset.region).filter(|(_, r)| **r == kind).map(|(p, _)| *p).collect()
    };
    let (body, mut straight) = (h.asset.body.as_ref().unwrap(), Geometry::default());
    h.evaluate(&[0.0; 72], &vec![0.0; h.asset.pose_names.len()][..].into(), &mut straight);
    let top = of(&straight, region::SKIN).iter().map(|p| p[1]).fold(f32::MIN, f32::max);
    let sole = of(&straight, region::SOLE).iter().map(|p| p[1]).fold(f32::MAX, f32::min);
    let tall = top - sole + body.floor; // bare feet stand at 0, and soles on the floor below that

    let hanging = of(&posture(&h, &[("arm_out", 6.0)]).1, region::SWEATER);
    let (left, right) = hanging.iter().fold((f32::MIN, f32::MAX), |(a, b), p| match p[1] {
        y if (134.0..143.0).contains(&y) => (a.max(p[0]), b.min(p[0])),
        _ => (a, b),
    });
    println!("{tall:.1} cm tall, {:.1} cm across the shoulders", left - right);
    assert!((tall - 180.1).abs() < 1.0, "{tall} cm tall");
    assert!((left - right - 50.4).abs() < 1.5, "{} cm across the shoulders", left - right);
}

#[test]
fn b16_builds_are_checked() {
    let parse = |fields: &str| Scene::parse(&format!(r#"{{"version":1,"fps":30,"duration":1{fields}}}"#));
    let refused = |build: &str| parse(&format!(r#","body":{{}},"build":{build}"#)).unwrap_err().to_string();
    assert!(refused(r#"{"legs":3}"#).contains("no `legs`; a build has shoulders, hips"));
    assert!(refused(r#"{"thighs":30}"#).contains("thighs takes -12 to 14 cm, not 30"));
    let e = parse(r#","build":{"thighs":3}"#).unwrap_err().to_string();
    assert!(e.contains("a head has no bones to change"), "{e}");
    // Someone who was made without the build cannot play its scene.
    let e = Take::bake(person(), &scene(r#","build":{"thighs":3}"#), Profile::LIVE).err().unwrap();
    assert!(e.to_string().contains("does not have the build"), "{e}");
}

#[test]
fn b17_cloth_hangs_by_the_same_rule_for_everyone() {
    // Someone who is barely not the average person is hung by the engine, and the average person by `tools/dress.py`.
    let (a, b) = (person(), Head::new(person().asset.clone(), &[1e-4]));
    let apart = a.neutral.iter().zip(&b.neutral).map(|(a, b)| len(sub(*a, *b))).fold(0.0, f32::max);
    println!("{:.3} mm apart", apart * 10.0);
    assert!(apart < 0.02, "{apart} cm");
}
