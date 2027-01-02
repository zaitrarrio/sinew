"""Tests P1 to P14 and P16 to P24 from docs/TDD-002-performance.md.

P7 and P10 are skipped unless `task voice -- --align` has run.
"""
import difflib, io, json, math, pathlib, subprocess, sys, tempfile, unittest, unittest.mock, wave
from contextlib import redirect_stdout

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import perform, posture, voice
from perform import Take, ease


class Spelled:
    """A voice that reads IPA symbols separated by spaces, all equally long. A dot is a pause."""

    rate = 8000

    def __init__(self, step=0.1):
        self.step = step

    def say(self, text, starred=()):
        symbols, step = text.split(), self.step
        phones = [(i * step, (i + 1) * step, s) for i, s in enumerate(symbols) if s != "."]
        pcm = bytes(2 * round(len(symbols) * step * self.rate))
        return voice.Speech(pcm, phones, [len(text[:a].split()) * step for a, _ in starred])


def value(keys, t):
    """Sample a track as Sinew does."""
    if not keys or t <= keys[0][0]:
        return keys[0][1] if keys else 0.0
    for (a, x), (b, y) in zip(keys, keys[1:]):
        if t < b:
            return x + (y - x) * ease(a, b, t)
    return keys[-1][1]


def simulate(scene, muscle):
    """What the face does with a track: Sinew's 120 ticks a second and its 15 ms rise and 50 ms fall (ADR-002)."""
    now, out = value(scene["muscles"].get(muscle), 0), []
    for i in range(round(scene["duration"] * 120)):
        goal = value(scene["muscles"].get(muscle), i / 120)
        now = goal + (now - goal) * math.exp(-1 / 120 / (0.015 if goal > now else 0.050))
        out.append(now)
    return out


class Mouth:
    """How far a scene's mouth is open, 0 to 1, and what still pulls the lips apart."""

    def __init__(self, scene):
        self.tracks = {m: simulate(scene, m) for m in ("digastric", "masseter", "depressor_labii", "levator_labii")}

    def jaw(self, t):
        i = round(t * 120)
        return max(0.0, self.tracks["digastric"][i] - self.tracks["masseter"][i])

    def parting(self, t):
        return self.tracks["depressor_labii"][round(t * 120)] + self.tracks["levator_labii"][round(t * 120)]


class PerformTest(unittest.TestCase):
    def test_p1_p2_lips_meet_on_p_b_m_and_part_on_vowels(self):
        line = "ɑ p ɑ b æ m ɔ b aɪ m ɑ"
        for feeling in ("neutral", "joy", "surprise"):
            take = Take(Spelled()).feel(feeling).hold(1)
            start = take.now
            scene = take.say(line, breath=0).compile()
            mouth = Mouth(scene)
            for i, sound in enumerate(line.split()):
                a = start + i / 10
                frames = [f / 24 for f in range(round(scene["duration"] * 24)) if a <= f / 24 < a + 0.1]
                with self.subTest(feeling=feeling, sound=sound, at=a):
                    if sound in "pbm":
                        self.assertLess(min(mouth.jaw(t) for t in frames), 0.05)
                        self.assertLess(min(mouth.parting(t) for t in frames), 0.1)
                    elif sound in "ɑæɔ":
                        self.assertGreater(max(mouth.jaw(a + j / 100) for j in range(11)), 0.3)

    def test_p1_fast_closures_still_land_on_a_video_frame(self):
        step = 0.055
        line = ("ɑ p ɑ b æ m ɔ b ɑ " * 4).split()
        scene = Take(Spelled(step)).say(" ".join(line), breath=0).compile()
        mouth = Mouth(scene)
        for i, sound in enumerate(line):
            if sound in "pbm":
                middle = (i + 0.5) * step
                frames = [f / 24 for f in range(round(scene["duration"] * 24)) if abs(f / 24 - middle) < 1 / 24]
                with self.subTest(sound=sound, at=middle):
                    self.assertLess(min(mouth.jaw(t) for t in frames), 0.05)

    def test_effort_opens_vowels_and_not_closures(self):
        opening = {}
        for effort in (0.6, 1.0, 1.6):
            mouth = Mouth(Take(Spelled()).say("ɑ p ɑ b æ m ɑ", breath=0, effort=effort).compile())
            opening[effort] = max(mouth.jaw(0.2 + j / 100) for j in range(11))
            for middle in (0.15, 0.35, 0.55):
                frames = [f / 24 for f in range(17) if abs(f / 24 - middle) < 1 / 24]
                self.assertLess(min(mouth.jaw(t) for t in frames), 0.05, effort)
        self.assertLess(opening[0.6] + 0.1, opening[1.0])
        self.assertLess(opening[1.0] + 0.1, opening[1.6])

    def test_the_script_has_what_the_voice_must_not_read(self):
        take = Take(Spelled()).say("[Sigh] m *ɑ* m", direct="a whisper")
        self.assertEqual(take.script, [{"line": "[Sigh] m ɑ m", "direct": "a whisper"}])
        self.assertEqual([shape for *_, shape, _ in take.mouth], ["closed", "open", "closed"])
        self.assertAlmostEqual(take.stresses[0] - take.lines[0][0], 0.1, places=3)

    def test_the_mouth_closes_in_a_pause(self):
        mouth = Mouth(Take(Spelled()).say("ɑ ɑ . . . . ɑ ɑ", breath=0).compile())
        self.assertGreater(mouth.jaw(0.1), 0.3)
        self.assertLess(mouth.jaw(0.4), 0.05)

    def test_p3_sinew_accepts_every_feeling_and_sound(self):
        sinew = ROOT / "target/release/sinew"
        if not sinew.is_file():
            self.skipTest("needs `task native`")
        take = Take(Spelled(), hair={"top": 7}).camera(distance=50)
        for name in perform.FEELINGS:
            take.feel(name).look(20, -10).hold(0.3)
            take.mask(name).hold(0.1).unmask()
        for name in perform.REACTIONS:
            take.react(name).hold(0.3)
        take.say("*" + " ".join(perform.SOUNDS) + "*").camera(distance=60).camera(distance=40)
        with tempfile.TemporaryDirectory() as folder:
            take.write(pathlib.Path(folder) / "all")
            run = subprocess.run([sinew, "fingerprint", f"{folder}/all.json"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_p4_takes_repeat(self):
        build = lambda seed: Take(Spelled(), seed=seed).feel("warm").say("m ɑ *m ɑ*").look(12).hold(5)
        take = build(3)
        self.assertEqual(take.compile(), take.compile())
        self.assertEqual(take.compile(), build(3).compile())
        self.assertNotEqual(take.compile(), build(4).compile())

    def test_p5_a_one_sided_feeling_leaves_the_next_one_even(self):
        scene = Take(Spelled()).feel("wry").hold(1).feel("joy").hold(1).compile()
        left, right = (scene["muscles"][f"zygomaticus_major_{s}"] for s in "LR")
        self.assertGreater(value(left, 0.9), value(right, 0.9) + 0.4)
        self.assertGreater(min(value(left, 2), value(right, 2)), 0.7)
        self.assertLess(abs(value(left, 2) - value(right, 2)), 0.2 * value(left, 2))

    def test_p11_a_cue_lands_on_its_word(self):
        take = Take(Spelled())
        take.say("m ɑ {one} m ɑ *m {two}ɑ* d ɑ{three}", breath=0.5, one=lambda: take.look(10),
                 two=lambda: take.feel("joy"), three=lambda: take.head(bend=5).beat("over"))
        self.assertEqual([round(t, 3) for t, *_ in take.looks[1:]], [0.7])
        self.assertEqual([round(t, 3) for t, *_ in take.feelings[1:]], [1.0])
        self.assertEqual([round(t, 3) for t, *_ in take.turns[1:]], [1.3])
        self.assertEqual([round(t, 3) for t in take.stresses], [0.9])
        self.assertEqual(take.beats, [(1.3, "over")])
        self.assertEqual(take.script[0]["line"], "m ɑ m ɑ m ɑ d ɑ")
        self.assertAlmostEqual(take.now, 1.3, places=3)
        plain = Take(Spelled()).say("m ɑ m ɑ *m ɑ* d ɑ", breath=0.5)
        self.assertEqual(take.mouth, plain.mouth)

    def test_p12_a_mask_hides_the_mouth_and_not_the_brow(self):
        face = lambda take, t, m: value(take.compile()["muscles"].get(m), t)
        bare = Take(Spelled()).feel("sad").hold(3)
        hidden = Take(Spelled()).feel("sad").mask("warm").hold(3)
        for muscle, low, high in (("depressor_anguli_oris_L", 0.0, 0.4), ("frontalis_medial_L", 0.7, 1.01)):
            share = face(hidden, 2, muscle) / face(bare, 2, muscle)
            self.assertGreaterEqual(share, low, muscle)
            self.assertLess(share, high, muscle)
        smile = Take(Spelled()).feel("warm").hold(3)
        self.assertGreater(face(hidden, 2, "zygomaticus_major_L"), 0.9 * face(smile, 2, "zygomaticus_major_L"))
        self.assertLess(face(hidden, 2, "orbicularis_oculi_orbital_L"),  # the eyes do not smile
                        0.4 * face(smile, 2, "orbicularis_oculi_orbital_L"))
        cracked = Take(Spelled()).feel("sad").mask("warm").hold(1).unmask(over=0.5).hold(2)
        for muscle in ("depressor_anguli_oris_L", "frontalis_medial_L"):
            self.assertAlmostEqual(face(cracked, 2.5, muscle), face(bare, 2.5, muscle), delta=0.02)
        self.assertLess(face(cracked, 2.5, "zygomaticus_major_L"), 0.02)

    def test_p13_reactions_pass_and_leave_the_lips_to_speech(self):
        line = "ɑ p ɑ b æ m ɔ b aɪ m ɑ"
        for name in perform.REACTIONS:
            with self.subTest(name):
                still = Take(Spelled()).hold(4).compile()
                moved = Take(Spelled()).hold(0.5).react(name).hold(3.5).compile()
                turned = lambda k, t: abs(value(moved["head"][k], t) - value(still["head"][k], t))
                change = lambda t: (sum(abs(value(keys, t)) for keys in moved["muscles"].values())
                                    + sum(turned(k, t) for k in still["head"]))
                self.assertGreater(max(change(0.5 + i / 20) for i in range(40)), 0.25)
                self.assertLess(change(3.5), 0.15)
                take = Take(Spelled()).react(name)
                mouth = Mouth(take.say(line, breath=0).compile())
                for i, sound in enumerate(line.split()):
                    if sound in "pbm":
                        frames = [f / 24 for f in range(27) if i / 10 <= f / 24 < i / 10 + 0.1]
                        self.assertLess(min(mouth.jaw(t) for t in frames), 0.05, sound)
                        self.assertLess(min(mouth.parting(t) for t in frames), 0.1, sound)
                opened = take.compile()["muscles"]["digastric"]
                plain = Take(Spelled()).say(line, breath=0).compile()["muscles"]["digastric"]
                self.assertLess(max(abs(value(opened, t / 50) - value(plain, t / 50)) for t in range(5, 50)), 0.1)

    def test_p14_listening_moves_and_staring_does_not_blink(self):
        scene, still = Take(Spelled()).listen(6).compile(), Take(Spelled()).hold(6).compile()
        for part, name, least in (("gaze", "yaw", 1.0), ("muscles", "frontalis_medial_L", 0.03)):
            more = lambda t: value(scene[part][name], t) - value(still[part].get(name), t)
            for start in range(0, 9):
                window = [more(0.3 + start / 2 + i / 30) for i in range(46)]
                self.assertGreater(max(window) - min(window), least, name)
        scene = Take(Spelled()).hold(1).stare(5).look(20).hold(7).compile()
        self.assertEqual([t for t in scene["blinks"] if 1 <= t < 6], [])
        self.assertTrue([t for t in scene["blinks"] if 6 <= t < 6.5])

    def channels(self):
        """Sinew's own list of body channels."""
        sinew = ROOT / "target/release/sinew"
        if not sinew.is_file():
            self.skipTest("needs `task native`")
        return json.loads(subprocess.run([sinew, "channels"], check=True, capture_output=True, text=True).stdout)

    def body(self, **kw):
        return Take(Spelled(), body=True, **kw)

    @staticmethod
    def at(scene, channel, t):
        """A body channel at a time, at rest if nothing moves it."""
        rest = posture.CHANNELS[posture.plain(channel)].rest
        keys = scene["body"].get(channel)
        return value(keys, t) if keys else rest

    def test_p16_channels_are_the_ones_sinew_has(self):
        theirs = self.channels()
        for c in theirs:
            mine = posture.CHANNELS[posture.plain(c["name"])]
            self.assertEqual((mine.least, mine.most, mine.unit), (c["min"], c["max"], c["unit"]), c["name"])
            self.assertAlmostEqual(mine.rest, c["rest"], places=6, msg=c["name"])
            self.assertEqual(mine.paired, c["name"][-2:] in ("_L", "_R"), c["name"])
        self.assertEqual(len(theirs), sum(1 + c.paired for c in posture.CHANNELS.values()))

    def test_p16_sinew_accepts_every_direction_to_the_body(self):
        self.channels()
        take = self.body(holds={"R": "key"}).camera(12, 4, 190, on="waist")
        for name in perform.FEELINGS:
            take.feel(name, 1.5).hold(0.2).mask(name).hold(0.1).unmask()
        for name in perform.REACTIONS:
            take.react(name, 1.5).hold(0.3)
        for place in posture.PLACES:
            take.arm("LR", place, 1.1).hold(0.2)
        for shape in posture.SHAPES:
            take.hand("L", shape).hold(0.2)
        take.step(forward=-30).hold(2).step(left=20).camera(on=(0, 100, 0)).say("ɑ *m* ɑ").pose(weight=-1, turn=20)
        scene = take.hold(1).compile()
        for name, keys in scene["body"].items():
            c = posture.CHANNELS[posture.plain(name)]
            self.assertTrue(all(c.least <= x <= c.most for _, x in keys), name)
        self.assertEqual(len(scene["aim"]), len(scene["camera"]))
        self.assertEqual(scene["holds"], {"R": "key"})
        with tempfile.TemporaryDirectory() as folder:
            take.write(pathlib.Path(folder) / "all")
            run = subprocess.run([ROOT / "target/release/sinew", "fingerprint", f"{folder}/all.json"], cwd=ROOT,
                                 capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_p16_arms_and_hands_go_where_they_are_sent(self):
        take = self.body().hold(1).arm("R", "offer", 0.5, over=0.6).hand("R", "open", over=0.3).hold(2)
        scene, offer = take.compile(), posture.PLACES["offer"]
        for name in ("arm_forward", "elbow_bend", "forearm_turn_in"):
            c = posture.CHANNELS[name]
            self.assertAlmostEqual(self.at(scene, f"{name}_R", 2.5), (c.rest + offer[name]) / 2, delta=1.5, msg=name)
            self.assertAlmostEqual(self.at(scene, f"{name}_R", 0.9), c.rest, delta=1.5, msg=name)
            self.assertAlmostEqual(self.at(scene, f"{name}_L", 2.5), c.rest, delta=1.5, msg=name)
        self.assertLess(self.at(scene, "fingers_curl_R", 2.5), 0.15)
        # What is set before any time passes is how the person stands from the first frame.
        scene = self.body().feel("sad", over=0.5).arm("L", "chest").pose(weight=0.7).hold(1).compile()
        self.assertAlmostEqual(self.at(scene, "elbow_bend_L", 0), posture.PLACES["chest"]["elbow_bend"], delta=1.5)
        self.assertAlmostEqual(self.at(scene, "spine_bend", 0), posture.STANCES["sad"]["spine_bend"], delta=0.5)
        self.assertAlmostEqual(self.at(scene, "weight", 0), 0.7, delta=0.2)

    def test_p17_steps_do_not_slide(self):
        ways = (dict(forward=-30), dict(forward=35), dict(left=25), dict(forward=-15, left=-20))
        for way, turn in [*((way, 0) for way in ways), (ways[1], 90), (ways[3], -35)]:
            take = self.body().pose(turn=turn).hold(0.5).step(**way).hold(2).step(forward=10).hold(2)
            c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
            scene = take.compile()
            lifted = {"L": 0.0, "R": 0.0}
            for foot in "LR":
                standing = None
                for i in range(round(scene["duration"] * 60)):
                    t = i / 60
                    up = self.at(scene, f"foot_up_{foot}", t)
                    lifted[foot] = max(lifted[foot], up)
                    ahead = self.at(scene, f"foot_forward_{foot}", t)
                    aside = self.at(scene, f"foot_out_{foot}", t) * (1 if foot == "L" else -1)
                    now = (self.at(scene, "move_forward", t) + c * ahead - s * aside,
                           self.at(scene, "move_left", t) + s * ahead + c * aside)
                    if up > 0.1:
                        standing = None
                    elif standing is None:
                        standing = now
                    else:
                        self.assertLess(math.dist(standing, now), 0.1, f"{way}, {foot} at {t:.2f} s")
                    other = self.at(scene, f"foot_up_{'R' if foot == 'L' else 'L'}", t)
                    self.assertLess(min(up, other), 0.1, "one foot stays down")
            self.assertGreater(min(lifted.values()), 2)
            end = scene["duration"]
            ahead, aside = way.get("forward", 0) + 10, way.get("left", 0)
            self.assertAlmostEqual(self.at(scene, "move_forward", end), c * ahead - s * aside, delta=0.1)
            self.assertAlmostEqual(self.at(scene, "move_left", end), s * ahead + c * aside, delta=0.1)

    def test_p23_a_cut_is_a_cut(self):
        take = Take(Spelled()).camera(distance=60).hold(1).camera(distance=50).camera(10, 5, 90, cut=True).hold(1)
        take.camera(20, 5, 90).hold(1).camera(distance=40, cut=True).hold(1)
        keys = take.compile()["camera"]
        frame = lambda t: [value([[k[0], k[i]] for k in keys], t) for i in (1, 2, 3)]
        self.assertAlmostEqual(frame(0.998)[2], 50, delta=0.1)  # a push that ends as the cut comes
        self.assertEqual(frame(1), [10, 5, 90])
        self.assertEqual(frame(2.998), [20, 5, 90])  # and a shot that holds until it does
        self.assertEqual(frame(3), [0, 0, 40])
        self.assertTrue(all(a[0] < b[0] for a, b in zip(keys, keys[1:])))
        whole = self.body().camera(on="body").hold(1).camera(on="face", cut=True).hold(1).compile()
        self.assertEqual([k[0] for k in whole["aim"]], [k[0] for k in whole["camera"]])
        with self.assertRaisesRegex(perform.Failure, "nothing to cut from"):
            Take(Spelled()).camera(cut=True)

    def test_p18_looking_ahead_holds_the_other_person(self):
        def face(take, t):
            """Where the face points, in degrees: what the head does on top of the trunk."""
            s = take.compile()
            lean = 1.5 * self.at(s, "weight", t)  # standing on one leg
            return [value(s["head"]["twist"], t) + self.at(s, "spine_twist", t) + self.at(s, "pelvis_twist", t),
                    value(s["head"]["lean"], t) + self.at(s, "spine_lean", t) + self.at(s, "pelvis_lean", t) - lean,
                    value(s["head"]["bend"], t) + self.at(s, "spine_bend", t) + self.at(s, "pelvis_bend", t)]
        straight = face(self.body().hold(3), 2)
        moves = [lambda t: t.pose(spine_bend=25, over=0.5), lambda t: t.pose(pelvis_bend=20, spine_twist=-30),
                 lambda t: t.pose(spine_lean=12, weight=1)]
        moves += [lambda t, name=name: t.feel(name, 1.4) for name in perform.FEELINGS]
        for i, move in enumerate(moves):
            take = self.body().hold(0.5)
            move(take)
            for a, b in zip(face(take.hold(2.5), 2), straight):
                self.assertAlmostEqual(a, b, delta=0.5, msg=f"move {i}")

    def test_p19_a_mask_does_not_hide_the_stance(self):
        slump = lambda take: self.at(take.hold(3).compile(), "spine_bend", 2.5) - self.at(
            self.body().hold(3).compile(), "spine_bend", 2.5)
        bare = slump(self.body().feel("sad", 1.2))
        self.assertGreater(bare, 3)
        self.assertGreater(slump(self.body().feel("sad", 1.2).mask("joy")), 0.7 * bare)

    def test_p20_a_busy_arm_stays_busy(self):
        calm = self.body().arm("R", "offer").hand("R", "open").hold(3).compile()
        shrug = self.body().arm("R", "offer").hand("R", "open").hold(1).react("shrug").hold(2).compile()
        most = lambda name: max(abs(self.at(shrug, name, t / 20) - self.at(calm, name, t / 20)) for t in range(60))
        for name in ("arm_forward", "elbow_bend", "forearm_turn_in"):
            self.assertLess(most(f"{name}_R"), 2, name)
        self.assertGreater(most("elbow_bend_L"), 20)
        self.assertGreater(min(most("shoulder_up_L"), most("shoulder_up_R")), 8)

    def test_p21_the_body_never_freezes(self):
        scene = self.body().hold(12).compile()
        for name, least in (("breath", 0.1), ("weight", 0.01), ("elbow_bend_L", 0.2), ("arm_forward_R", 0.1)):
            for start in range(10):
                seen = [self.at(scene, name, start + i / 30) for i in range(61)]
                self.assertGreater(max(seen) - min(seen), least, f"{name} from {start} s")
        scene = self.body().hold(1).say("m ɑ m ɑ m ɑ m ɑ m ɑ m ɑ", breath=0.5).hold(1).compile()
        self.assertGreater(self.at(scene, "breath", 1.5), 0.8)  # in before the line, out along it
        self.assertLess(self.at(scene, "breath", 2.6), 0.3)

    def test_p22_the_body_leaves_the_face_alone(self):
        def play(**kw):
            take = Take(Spelled(), seed=5, **kw).feel("sad").mask("joy").look(12, -5).hold(1)
            take.say("m ɑ *m {go}ɑ* d ɑ", go=lambda: take.react("flinch").unmask()).react("sigh").listen(2)
            return take.hold(1).compile()
        head, body = play(), play(body=True)
        for part in ("muscles", "gaze", "blinks"):
            self.assertEqual(head[part], body[part], part)
        self.assertEqual(sorted(head), sorted(set(body) - {"body", "aim"}))
        self.assertNotIn("holds", body)
        self.assertEqual(play(body=True), body)  # and the same take is the same performance

    def test_p24_a_take_can_cast_a_build(self):
        self.channels()

        def play(body, **kw):
            take = Take(Spelled(), seed=5, body=body, **kw).camera(4, 3, 200, on="waist").feel("sad").arm("R", "offer")
            take.say("m ɑ *m ɑ* d ɑ").camera(0, 2, 300, on="body").step(forward=12)
            return take.hold(1).compile()
        usual, man = play(True), play("man")
        theirs = posture.BUILDS["man"]
        self.assertEqual((man["build"], man["identity"]), (theirs["build"], theirs["identity"]))
        self.assertNotIn("build", usual)
        for track in set(usual) - {"identity", "aim"}:
            self.assertEqual(usual[track], man[track], track)
        legs, trunk = theirs["build"]["thighs"] + theirs["build"]["shins"], theirs["build"]["torso"]
        for a, b in zip(usual["aim"], man["aim"]):
            self.assertEqual((a[0], a[1], a[3]), (b[0], b[1], b[3]))
            self.assertTrue(0.4 * legs < b[2] - a[2] < legs + trunk, (a, b))
        face = posture.frames(theirs["build"])["face"][1] - posture.FRAMES["face"][1]
        self.assertAlmostEqual(face, legs + trunk + theirs["build"]["neck"])
        # Flesh of their own comes on top of the build's.
        self.assertAlmostEqual(play("man", identity=[1.0])["identity"][0], theirs["identity"][0] + 1)
        with tempfile.TemporaryDirectory() as folder:
            scene = pathlib.Path(folder) / "man.json"
            scene.write_text(json.dumps(man))
            subprocess.run([ROOT / "target/release/sinew", "fingerprint", scene], check=True, capture_output=True)
        # The example scene is the same man.
        example = json.loads((ROOT / "scenes/man.json").read_text())
        self.assertEqual((example["build"], example["identity"]), (theirs["build"], theirs["identity"]))

    def test_p8_mistakes_with_the_body_are_named(self):
        for call in (lambda t: t.arm("R", "offer"), lambda t: t.hand("R", "open"), lambda t: t.step(forward=10),
                     lambda t: t.pose(weight=1), lambda t: t.camera(on="waist")):
            with self.assertRaisesRegex(perform.Failure, r"Take\(voice, body=True\)"):
                call(Take(Spelled()))
        with self.assertRaisesRegex(perform.Failure, r"Take\(voice, body=True\)"):
            Take(Spelled(), holds={"R": "key"})
        take = self.body()
        for call, message in (
                (lambda: take.arm("right", "offer"), "'right'; a side is L, R or LR"),
                (lambda: take.arm("R", "up"), "unknown place 'up'; try rest, palm, offer"),
                (lambda: take.hand("R", "fist"), "unknown hand 'fist'; try loose, open"),
                (lambda: take.pose(elbow=40), "no channel 'elbow'; did you mean elbow_bend"),
                (lambda: take.pose(elbow_bend_R=200), "elbow_bend_R takes 4 to 145, not 200"),
                (lambda: take.pose(weight_L=1), "weight has no sides"),
                (lambda: take.camera(on="knees"), "unknown framing 'knees'; try face, chest"),
                (lambda: take.step(), "where to"),
                (lambda: take.step(forward=80), "at most 50 cm"),
                (lambda: take.hold(1).step(forward=10).step(forward=10), "still stepping"),
                (lambda: Take(Spelled(), body="men"), "unknown body 'men'; try man"),
                (lambda: self.body(holds={"R": "sword"}), "unknown thing 'sword'; try key"),
                (lambda: self.body(holds={"right": "key"}), "'right'; a hand is L or R")):
            with self.assertRaisesRegex(perform.Failure, message):
                call()

    def test_the_score_lists_what_happens_when(self):
        take = Take(Spelled()).beat("He knows").feel("sad", 1.2).mask("warm")
        take.say("m ɑ {go}m ɑ", breath=0.5, go=lambda: take.react("swallow")).listen(1)
        lines = take.score()
        self.assertEqual([line.split()[1] for line in lines], ["beat", "feel", "mask", "say", "react", "listen"])
        self.assertIn("He knows", lines[0])
        self.assertEqual([float(line.split()[0]) for line in lines], [0, 0, 0, 0.5, 0.7, 0.9])

    def test_p6_sound_and_picture_last_equally_long(self):
        with tempfile.TemporaryDirectory() as folder:
            stem = pathlib.Path(folder) / "new" / "t"
            scene = Take(Spelled()).say("m ɑ").hold(0.333).write(stem)
            with wave.open(f"{stem}.wav") as w:
                self.assertAlmostEqual(w.getnframes() / w.getframerate(), scene["duration"], delta=1 / w.getframerate())
        self.assertAlmostEqual(scene["duration"] * 24 % 1, 0)

    def test_stress_lands_on_the_starred_word(self):
        scene = Take(Spelled()).say("d ə d ə d ə d ə *d ɑ* d ə d ə d ə d ə", breath=0).compile()
        brow = scene["muscles"]["frontalis_medial_L"]
        self.assertGreater(value(brow, 0.95), 0.25)
        self.assertLess(value(brow, 0.5), 0.01)
        self.assertLess(value(brow, 1.7), 0.01)

    def test_keys_stay_within_tolerance(self):
        curve = [ease(0, 20, i) * (1 - 0.7 * ease(35, 90, i)) for i in range(121)]
        keys = perform.reduce(curve, 0.006)
        self.assertLess(len(keys), 30)
        self.assertLess(max(abs(value(keys, i / perform.RATE) - x) for i, x in enumerate(curve)), 0.0065)

    def test_blinks_are_spaced_and_inside_the_take(self):
        take = Take(Spelled()).look(20, 0)
        for _ in range(4):
            take.say("m ɑ").look(-15, 5).hold(3).look(0, 0)
        scene = take.compile()
        blinks = scene["blinks"]
        self.assertGreater(len(blinks), 4)
        self.assertGreater(blinks[0], 0.3)
        self.assertLess(blinks[-1], scene["duration"] - 0.2)
        self.assertGreater(min(b - a for a, b in zip(blinks, blinks[1:])), 0.8)

    def test_p8_mistakes_are_named(self):
        take = Take(Spelled())
        with self.assertRaisesRegex(perform.Failure, "'happy'; try neutral, warm, joy"):
            take.feel("happy")
        with self.assertRaisesRegex(perform.Failure, r"unmatched \*"):
            take.say("m *ɑ")
        with self.assertRaisesRegex(perform.Failure, "'gulp'; try swallow"):
            take.react("gulp")
        with self.assertRaisesRegex(perform.Failure, "{now} in 'm {now}ɑ' has no direction; pass now="):
            take.say("m {now}ɑ")
        with self.assertRaisesRegex(perform.Failure, "'later' is not marked"):
            take.say("m ɑ", later=lambda: take.look(3))
        for move in (lambda: take.hold(1), lambda: take.say("m"), lambda: take.listen(1)):
            with self.assertRaisesRegex(perform.Failure, "cannot move time"):
                take.say("m {now}ɑ", now=move)
        with self.assertRaisesRegex(perform.Failure, "said nothing"):
            take.say(" . ")
        with self.assertRaisesRegex(perform.Failure, "empty"):
            Take(Spelled()).compile()
        with self.assertRaisesRegex(voice.Failure, "unknown voice festival"):
            voice.load("festival")
        with tempfile.TemporaryDirectory() as folder, self.assertRaisesRegex(voice.Failure, "no .wav files"):
            voice.load(f"recorded:{folder}")
        with tempfile.TemporaryDirectory() as folder, self.assertRaisesRegex(voice.Failure, "task voice"):
            voice.Kokoro(folder=pathlib.Path(folder))

    def test_a_download_that_fails_its_checksum_is_not_kept(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            folder = pathlib.Path(folder)
            with unittest.mock.patch.object(voice.urllib.request, "urlopen", lambda *_, **__: io.BytesIO(b"junk")):
                with self.assertRaisesRegex(voice.Failure, "checksum"):
                    voice.fetch(folder)
            self.assertEqual([f for f in folder.rglob("*") if f.is_file()], [])


class VoiceTest(unittest.TestCase):
    LINES = ["Zoe chose a house with a fresh green fence, just as she wished.",
             "Is this the session? Yes, she said, as soon as Sasha finishes.",
             "These cheap shoes squeak. His sister says he should use soap."]

    def voice(self, spec):
        try:
            return voice.load(spec)
        except voice.Failure as e:
            self.skipTest(str(e))

    def test_phonemes_are_in_order_and_inside_the_sound(self):
        for spec in ("espeak", "kokoro"):
            with self.subTest(spec):
                v = self.voice(spec)
                text = "Well, it’s *fine* now… isn’t it? I paid $3.50 — *really*."
                stars = [(text.index(w), text.index(w) + len(w)) for w in ("fine", "really")]
                speech = v.say(text.replace("*", " "), stars)
                length = len(speech.pcm) / 2 / v.rate
                self.assertGreater(len(speech.phones), 25)
                for (a, b, _), (c, _, _) in zip(speech.phones, speech.phones[1:]):
                    self.assertLess(a, b)
                    self.assertLessEqual(b, c + 1e-6)
                self.assertLessEqual(speech.phones[-1][1], length + 1e-6)
                sounds = [next(s for a, _, s in speech.phones if a >= at - 1e-6) for at in speech.stresses]
                self.assertEqual([s.strip("ˈˌ")[0] for s in sounds], ["f", "ɹ"])

    def test_p7_kokoro_phonemes_match_its_sound(self):
        for name in ("am_michael", "af_heart"):
            with self.subTest(name):
                v = self.voice(f"kokoro:{name}")
                np, step = v.np, v.rate // 200
                said, heard = [], []
                for line in self.LINES:
                    speech = v.say(line)
                    x = np.frombuffer(speech.pcm, "<i2") / 32768
                    n = len(x) // step
                    mask = np.zeros(n)
                    for a, b, sound in speech.phones:
                        if sound in ("s", "z", "ʃ", "tʃ"):
                            mask[round(a * 200):round(b * 200)] = 1
                    hiss = np.zeros(n)
                    for i in range(2, n - 2):  # more energy above 4 kHz than below 3 kHz
                        power = np.abs(np.fft.rfft(x[i * step - 240:i * step + 240] * np.hanning(480))) ** 2
                        hiss[i] = power[80:].sum() > max(power[3:60].sum(), 0.05)
                    said.append(np.pad(mask, 40))
                    heard.append(np.pad(hiss, 40))
                said, heard = np.concatenate(said), np.concatenate(heard)
                fit = {lag * 5: np.corrcoef(said, np.roll(heard, -lag))[0, 1] for lag in range(-30, 31)}
                best = max(fit, key=fit.get)
                print(f"{name}: sound {best:+d} ms from its phonemes, correlation {fit[best]:.2f}")
                self.assertLessEqual(abs(best), 20)
                self.assertGreater(fit[best], 0.5)


class RecordedTest(unittest.TestCase):
    """Another voice's lines stand in for an actor's: their true times are known."""

    def setUp(self):
        try:
            self.actor = voice.Kokoro("af_heart", speed=0.85)
            voice.Aligner()
        except voice.Failure as e:
            self.skipTest(str(e))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)

    def record(self, name, pcm, channels=1, rate=None):
        with wave.open(str(self.folder / name), "wb") as w:
            w.setnchannels(channels)
            w.setsampwidth(2)
            w.setframerate(rate or self.actor.rate)
            w.writeframes(pcm)

    def test_p10_phonemes_are_found_in_a_recording(self):
        lines = VoiceTest.LINES + ["Bob put a big pumpkin pie by the pub, and my mom popped up to grab it."]
        truth = [self.actor.say(line) for line in lines]
        for i, speech in enumerate(truth):
            self.record(f"{i}.wav", speech.pcm)
        actor, misses, total = voice.load(f"recorded:{self.folder}"), [], 0
        for line, want in zip(lines, truth):
            got = actor.say(line, [(0, 3)])
            self.assertEqual(len(got.stresses), 1)
            for (a, b, _), (c, _, _) in zip(got.phones, got.phones[1:]):
                self.assertLess(a, b)
                self.assertLessEqual(b, c + 1e-6)
            names = [[s for *_, s in speech.phones] for speech in (want, got)]
            for i, j, n in difflib.SequenceMatcher(None, *names, autojunk=False).get_matching_blocks():
                misses += [abs(got.phones[j + k][0] - want.phones[i + k][0]) * 1000 for k in range(n)]
            total += len(want.phones)
        misses.sort()
        middle, most = misses[len(misses) // 2], misses[int(len(misses) * 0.9)]
        print(f"recorded: {len(misses)} of {total} phonemes, half within {middle:.0f} ms, 90% within {most:.0f} ms")
        self.assertGreater(len(misses), 0.9 * total)
        self.assertLess(middle, 25)
        self.assertLess(most, 1000 / 24)
        with self.assertRaisesRegex(voice.Failure, "the folder has only 4"):
            actor.say("One more.")

    def test_a_sigh_before_the_line_opens_the_mouth_and_moves_nothing_else(self):
        np, line = self.actor.np, "The hard part was never the face."
        pcm = self.actor.say(line).pcm
        sigh = np.random.default_rng(1).normal(0, 900, 12_000).astype("<i2").tobytes()
        self.record("0.wav", pcm)
        self.record("1.wav", bytes(4_800) + sigh + bytes(14_400) + pcm)  # 0.1 s, half a second of breath, 0.3 s
        actor = voice.Recorded(self.folder)
        plain, sighed = actor.say(line).phones, actor.say(line).phones
        self.assertEqual(sighed[0][2], "h")
        self.assertAlmostEqual(sighed[0][1] - sighed[0][0], 0.5, delta=0.05)
        self.assertEqual([s for *_, s in sighed[1:]], [s for *_, s in plain])
        gap = [b[0] - a[0] for a, b in zip(plain, sighed[1:])]
        self.assertLess(max(gap) - min(gap), 0.045)

    def test_a_wrong_recording_is_refused(self):
        self.record("0.wav", self.actor.say("Zoe chose a house with a fresh green fence.").pcm)
        with self.assertRaisesRegex(voice.Failure, "does not sound like 'The hard part"):
            voice.Recorded(self.folder).say("The hard part was never the face.")
        self.record("0.wav", bytes(96_000))
        with self.assertRaisesRegex(voice.Failure, "does not sound like"):
            voice.Recorded(self.folder).say("The hard part was never the face.")
        self.record("0.wav", bytes(96_000), channels=2)
        with self.assertRaisesRegex(voice.Failure, "16-bit mono"):
            voice.Recorded(self.folder)


if __name__ == "__main__":
    unittest.main()
