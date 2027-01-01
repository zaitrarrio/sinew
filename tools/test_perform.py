"""Tests P1 to P10 from docs/TDD-002-performance.md. P7 and P10 are skipped unless `task voice -- --align` has run."""
import difflib, io, math, pathlib, subprocess, sys, tempfile, unittest, unittest.mock, wave
from contextlib import redirect_stdout

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import perform, voice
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
