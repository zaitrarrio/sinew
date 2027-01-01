"""Test P15 from docs/TDD-002-performance.md, and what audition.py does when a reading goes wrong."""
import argparse, contextlib, io, json, pathlib, sys, tempfile, textwrap, unittest, unittest.mock, wave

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
        self.assertIn("line 1: reading 4", said)
        made = self.folder / "a/readings"
        self.assertEqual(json.loads((made / "asked-4").read_text()), line)
        self.assertEqual((chosen / "001.wav").read_bytes(), next(made.glob("*-4.wav")).read_bytes())
        (made / "asked-4").unlink()
        self.listen(reader, 4, [line])  # a reading is made once
        self.assertFalse((made / "asked-4").exists())
        with self.assertRaisesRegex(audition.Failure, "no usable reading 2 of line 1, 'The hard part"):
            self.listen(reader, 4, [line], {("scene", 1): 2})

    def test_a_reader_that_hangs_or_is_missing(self):
        path = self.folder / "1.wav"
        slow = self.script("import time; time.sleep(30)")
        self.assertEqual(audition.read(slow, {}, path, 1, 1), "did not finish in 1 s")
        with self.assertRaisesRegex(audition.Failure, "cannot run the reader"):
            audition.read(str(self.folder / "nobody"), {}, path, 1, 1)
        self.assertFalse(path.exists())

    def test_picks_are_read_from_the_command_line(self):
        self.assertEqual(audition.pick("key_brave:2=3"), (("key_brave", 2), 3))
        with self.assertRaisesRegex(argparse.ArgumentTypeError, "should look like"):
            audition.pick("key_brave=3")


if __name__ == "__main__":
    unittest.main()
