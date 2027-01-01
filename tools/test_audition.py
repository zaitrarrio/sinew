"""Test P15 from docs/TDD-002-performance.md, and what audition.py does when a reading goes wrong."""
import argparse, contextlib, io, json, math, pathlib, re, sys, tempfile, textwrap, unittest, unittest.mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import audition, voice

READER = '''
import json, pathlib, sys, time, wave
sys.path.insert(0, TOOLS)
import voice
out, seed = sys.argv[1], int(sys.argv[2])
line = json.load(sys.stdin)
pathlib.Path(out).with_name(f"asked-{seed}").write_text(json.dumps(line))
if seed == 1:
    sys.exit("the model is asleep")
if seed == 2:
    line["line"] = "Nobody told us about the garden yet."
pcm, rate = voice.Kokoro("af_heart").say(line["line"]).pcm, 24_000
if seed == 3:
    pcm *= 9
with wave.open(out, "wb") as w:
    w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
    w.writeframes(pcm)
'''


class AuditionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)

    def script(self, code):
        path = self.folder / "reader.py"
        path.write_text(textwrap.dedent(code))
        return f"{sys.executable} -B {path}"

    def listen(self, reader, count, script, picks=None):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            chosen = audition.readings("scene", script, self.folder / "a", reader, count, 4, 60, picks or {})
        return chosen, said.getvalue()

    def test_p15_the_clearest_reading_is_kept(self):
        try:
            voice.Kokoro(), voice.Aligner()
        except voice.Failure as e:
            self.skipTest(str(e))
        line = {"line": "The hard part was never the face.", "direct": "a shout"}
        reader = self.script(READER.replace("TOOLS", repr(str(ROOT / "tools"))))
        chosen, said = self.listen(reader, 4, [line])
        self.assertIn("reading 1: the model is asleep", said)
        self.assertRegex(said, "reading 2: is unclear")
        self.assertRegex(said, r"reading 3: runs on for \d+")
        self.assertIn("line 1: clearest is reading 4", said)
        self.assertRegex(said, r"reading 4: \d+% heard, \d\.\d s, -\d+ dB, pitch \d+ Hz")
        made = self.folder / "a/readings"
        self.assertEqual(json.loads((made / "asked-4").read_text()), line)
        self.assertEqual((chosen / "001.wav").read_bytes(), next(made.glob("*-4.wav")).read_bytes())
        (made / "asked-4").unlink()
        self.listen(reader, 4, [line])  # a reading is made once
        self.assertFalse((made / "asked-4").exists())
        with self.assertRaisesRegex(audition.Failure, "no usable reading 2 of line 1, 'The hard part"):
            self.listen(reader, 4, [line], {1: 2})

    def test_the_manner_of_a_reading(self):
        try:
            np = voice.numeric()[0]
        except voice.Failure as e:
            self.skipTest(str(e))
        rate = 24_000
        t = np.arange(rate) / rate
        voiced = lambda pitch: sum(np.sin(math.tau * pitch * k * t) / k for k in range(1, 9)) * 0.1
        measure = lambda x: [float(n) for n in re.findall(r"-?\d+\.?\d*", audition.manner(np, x, rate))]
        for pitch in (85, 130, 240, 330):
            length, level, middle, bottom, top = measure(voiced(pitch))
            self.assertAlmostEqual(middle, pitch, delta=0.02 * pitch)
            self.assertLess(top - bottom, 0.03 * pitch)
        self.assertEqual(length, 1.0)
        self.assertAlmostEqual(measure(voiced(130) / 2)[1], measure(voiced(130))[1] - 6, delta=1.01)
        hiss = np.random.default_rng(2).normal(0, 0.05, rate)
        self.assertRegex(audition.manner(np, hiss, rate), "whispered")
        self.assertEqual(audition.manner(np, np.zeros(rate), rate), "silent")

    def test_a_reader_that_hangs_or_is_missing(self):
        path = self.folder / "1.wav"
        slow = self.script("import time; time.sleep(30)")
        self.assertEqual(audition.read(slow, {}, path, 1, 1), "did not finish in 1 s")
        with self.assertRaisesRegex(audition.Failure, "cannot run the reader"):
            audition.read(str(self.folder / "nobody"), {}, path, 1, 1)
        self.assertFalse(path.exists())

    def audition(self, *more):
        said = io.StringIO()
        command = ["audition.py", *(str(p) for p in sorted(self.folder.glob("*.py"))), "-o", str(self.folder / "out"),
                   "--size", "96x54", "--fps", "8", *more]
        with unittest.mock.patch.object(sys, "argv", command), contextlib.redirect_stdout(said):
            audition.main()
        return {f.stem: f.stat().st_mtime_ns for f in (self.folder / "out").glob("*.mp4")}

    def test_takes_are_previewed_side_by_side(self):
        if not audition.RENDERER.is_file():
            self.skipTest("run `task native`")
        take = """
            from perform import Take
            def take(voice):
                return Take(voice).beat("He waits").hold(0.5).beat("It lands").react("flinch").hold(MORE)
        """
        for name, more in (("one", "0.5"), ("two", "0.75")):
            (self.folder / f"{name}.py").write_text(textwrap.dedent(take).replace("MORE", more))
        try:
            first = self.audition()
        except voice.Failure as e:
            self.skipTest(str(e))
        self.assertEqual(set(first), {"one", "two"})
        probe = lambda f, what: audition.run("ffprobe", "-v", "error", "-show_entries", what, "-of", "csv=p=0",
                                             self.folder / "out" / f).split()
        self.assertEqual(probe("sheet.png", "stream=width,height"), ["960,540"])  # two beats across, two takes down
        self.assertEqual(probe("two.mp4", "stream=codec_type"), ["video", "audio"])
        self.assertAlmostEqual(float(probe("two.mp4", "format=duration")[0]), 1.25, delta=0.13)
        self.assertIn("beat    It lands", (self.folder / "out/one.txt").read_text())
        path = self.folder / "two.py"
        path.write_text(path.read_text().replace("flinch", "gasp"))
        second = self.audition()
        self.assertEqual(second["one"], first["one"])  # unchanged, so not rendered again
        self.assertNotEqual(second["two"], first["two"])
        with self.assertRaisesRegex(audition.Failure, "--pick one:3=1: there is no such"):
            self.audition("--pick", "one:3=1")

    def test_picks_are_read_from_the_command_line(self):
        self.assertEqual(audition.pick("key_brave:2=3"), (("key_brave", 2), 3))
        with self.assertRaisesRegex(argparse.ArgumentTypeError, "should look like"):
            audition.pick("key_brave=3")


if __name__ == "__main__":
    unittest.main()
