"""finish.py with stand-ins for fastvideo-rs's launcher and server. Spends nothing."""
import array, io, itertools, json, math, os, pathlib, random, re, stat, struct, subprocess, sys, tempfile, unittest, wave
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import finish

LAUNCHER = """#!/usr/bin/env bash
echo "$1 $2 cap=$FV_POD_CAP_S usd=$RUNPOD_GPU_MAX_DPH volume=$RUNPOD_VOLUME_ID config=$FV_SERVE_CONFIG" >> "$LOG"
case "$1:$MODE" in
  up:refused) echo "over the price cap" >&2; exit 1 ;;
  up:*) echo "pod123 fvk-secret" ;;
  down:sticky) [ "$(grep -c '^down' "$LOG")" -ge 2 ] ;;
esac
"""


class PodTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = pathlib.Path(temp.name)
        script = self.repo / "scripts/serve/runpod-pod.sh"
        script.parent.mkdir(parents=True)
        script.write_text(LAUNCHER)
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        self.log = self.repo / "log"
        self.enterContext(mock.patch.dict(os.environ, RUNPOD_API_KEY="k", LOG=str(self.log), MODE=""))
        self.enterContext(mock.patch.object(finish.time, "sleep"))
        self.ping = self.enterContext(mock.patch.object(finish.urllib.request, "urlopen"))
        self.ping.return_value.__enter__.return_value.status = 200

    def calls(self):
        return [line.split()[0] for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_pod_is_deleted_after_success(self):
        with finish.Pod(self.repo, finish.MINUTES) as server:
            self.assertEqual((server.base, server.key), ("https://pod123-8000.proxy.runpod.net", "fvk-secret"))
        self.assertEqual(self.calls(), ["up", "down"])
        self.assertIn("cap=2580 usd=2.7 volume=bz0ofkfx45 config=runpod-h3-ref2v.toml", self.log.read_text())

    def test_pod_is_deleted_when_the_job_fails_or_is_interrupted(self):
        for error in (finish.Failure, KeyboardInterrupt):
            self.log.unlink(missing_ok=True)
            with self.assertRaises(error), finish.Pod(self.repo, finish.MINUTES):
                raise error("stop")
            self.assertEqual(self.calls(), ["up", "down"])

    def test_pod_is_deleted_when_the_model_never_loads(self):
        self.ping.side_effect = finish.urllib.error.URLError("502")
        clock = iter(range(0, 10_000_000, 400))
        with mock.patch.object(finish.time, "monotonic", lambda: next(clock)):
            with self.assertRaises(finish.Failure), finish.Pod(self.repo, finish.MINUTES):
                self.fail("the pod was never ready")
        self.assertEqual(self.calls(), ["up", "down"])

    def test_a_failed_delete_is_retried(self):
        with mock.patch.dict(os.environ, MODE="sticky"):
            with finish.Pod(self.repo, finish.MINUTES):
                pass
        self.assertEqual(self.calls(), ["up", "down", "down"])

    def test_nothing_is_deleted_when_nothing_was_created(self):
        with mock.patch.dict(os.environ, MODE="refused"):
            with self.assertRaises(finish.Failure), finish.Pod(self.repo, finish.MINUTES):
                self.fail("no pod exists")
        self.assertEqual(self.calls(), ["up"])

    def test_missing_key_or_checkout_is_reported_before_renting(self):
        with self.assertRaisesRegex(finish.Failure, "FV_REPO"):
            finish.Pod(self.repo / "nowhere", 45)
        with mock.patch.dict(os.environ, RUNPOD_API_KEY=""), self.assertRaisesRegex(finish.Failure, "RUNPOD_API_KEY"):
            finish.Pod(self.repo, finish.MINUTES)


class MotionLengthTest(unittest.TestCase):
    """fastvideo-rs trims a reference to 17n + 5 frames; send a length it keeps whole."""

    def test_five_seconds_matches_the_124_frames_h3_returns(self):
        self.assertEqual(finish.motion_frames(5, 9.0), 124)

    def test_every_length_is_kept_whole_and_within_fifteen_seconds(self):
        for seconds in range(5, 16):
            frames = finish.motion_frames(seconds, 60)
            self.assertEqual(frames % 17, 5, seconds)
            self.assertLessEqual(frames, 15 * finish.FPS)

    def test_it_never_runs_past_the_scene(self):
        self.assertEqual(finish.motion_frames(5, 5.0), 107)

    def test_a_short_scene_stays_above_two_seconds(self):
        self.assertEqual(finish.motion_frames(5, 2.0), 48)


class PromptTest(unittest.TestCase):
    """The reference format of MiniMax's VIDEO_PROMPT_WRITING_GUIDE_ref_en.md."""

    SECTIONS = ["subject_definitions", "summary", "retention_analysis", "detailed_description",
                "overall_soundscape", "non_diegetic_music"]

    def test_every_variant_has_the_guides_sections_in_order(self):
        for name in finish.VARIANTS:
            text = finish.direction(name, "A man in a knit sweater.")
            self.assertEqual(re.findall(r"^(\w+):$", text, re.M), self.SECTIONS, name)
            self.assertIn("A man in a knit sweater.", text)
            self.assertIn("attribute_transfer", text)

    def test_only_photo_variants_cite_the_picture(self):
        for name, variant in finish.VARIANTS.items():
            self.assertEqual("<Picture 1>" in finish.direction(name, "x"), variant.photo, name)

    def test_hair_comes_from_the_photo_when_there_is_one(self):
        self.assertIn("hair or bare scalp exactly as in <Picture 1>", finish.direction("photo", "x"))
        self.assertNotIn("strands of hair", finish.direction("photo", "x"))
        self.assertIn("strands of hair", finish.direction("shaded", "x"))

    def test_a_photo_gives_the_person_and_not_the_framing(self):
        for name in ("photo", "normal-photo"):
            self.assertIn("Picture 1> is a portrait for likeness only", finish.direction(name, "x"))
            self.assertIn("hairless", finish.direction(name, "x"))

    def test_the_normal_map_is_explained_as_a_code_not_a_look(self):
        self.assertIn("surface direction", finish.direction("normal", "x"))
        self.assertNotIn("surface direction", finish.direction("shaded", "x"))

    def test_speech_is_quoted_and_its_sound_reused(self):
        line = "<Subject 1> (S1) whispers, <d>[English] Nobody wrote this smile.</d>"
        for name in finish.VARIANTS:
            text = finish.direction(name, "x", line)
            self.assertEqual(re.findall(r"^(\w+):$", text, re.M), self.SECTIONS, name)
            shot = text.split("detailed_description:")[1].split("overall_soundscape:")[0]
            self.assertIn(line, shot)
            self.assertNotIn("does not speak", text)
            self.assertIn("[reference generation + audio reuse]", text)
            self.assertIn("<Audio 1>: fully_copy - ", text)
        silent = finish.direction("shaded", "x")
        self.assertIn("does not speak", silent)
        self.assertNotIn("Audio", silent)


class StageTest(unittest.TestCase):
    """Whole people, what they hold, and cuts."""

    SCENE = {"duration": 20, "body": {}, "holds": {"R": "key"},
             "camera": [[0, 0, 4, 200], [5, 6, 4, 190], [5.001, 6, 30, 60], [8.5, 2, 30, 60], [8.501, 5, 9, 215]]}
    SHOTS = ["a closed hand, which opens.", "a view from the waist up. <Subject 1> (S1) says, <d>[English] Keep it.</d>"]

    def test_cuts_are_found_on_the_frame_that_shows_them(self):
        self.assertEqual(finish.Stage.of(self.SCENE, 0, 15),
                         finish.Stage(True, (("right", "key"),), (121 / 24, 205 / 24)))
        self.assertEqual(finish.Stage.of(self.SCENE, 7, 6).cuts, (37 / 24,))
        self.assertEqual(finish.Stage.of(self.SCENE, 9, 6).cuts, ())
        self.assertEqual(finish.Stage.of({"duration": 5}, 0, 5), finish.Stage())

    def test_the_cuts_are_the_ones_a_take_makes(self):
        import perform, voice
        t = perform.Take(voice.Espeak(), body=True).hold(1).camera(0, 4, 300, on="body").hold(1)
        t.camera(0, 4, 90, on="face", cut=True).hold(3.5)
        self.assertEqual(finish.Stage.of(t.compile(), 0, 5).cuts, (2.0,))

    def prompt(self, shots=SHOTS, **kw):
        return finish.direction("shaded", "A man.", "", finish.Stage.of(self.SCENE, 7, 6), shots, **kw)

    def test_every_shot_is_described_at_its_time(self):
        text = self.prompt()
        self.assertEqual(re.findall(r"^(\w+):$", text, re.M), PromptTest.SECTIONS)
        lines = text.split("detailed_description:")[1].split("overall_soundscape:")[0].strip().splitlines()
        self.assertTrue(lines[0].startswith("The target video is photorealistic"))
        self.assertEqual(lines[1:], [f"[Shot 1] The video opens on {self.SHOTS[0]}",
                                     f"[Shot 2] At 00:01.542, the shot cuts to {self.SHOTS[1]}"])
        self.assertIn("(appears in [Shot 1], [Shot 2])", text)
        self.assertIn("cuts and timing", text)

    def test_the_body_and_what_it_holds_are_named(self):
        text = self.prompt()
        for words in ("each finger", "the stance", "<Subject 3> is a small, worn metal house key", "in the right hand",
                      "<Subject 3> (appears in [Shot 1], [Shot 2]): partially_preserved"):
            self.assertIn(words, text)
        head = finish.direction("shaded", "A man.")
        for words in ("finger", "stance", "<Subject 3>", "[Shot 2]", "cuts"):
            self.assertNotIn(words, head)

    def test_words_in_a_shot_count_as_speech(self):
        self.assertIn("<Audio 1>: fully_copy", self.prompt())
        self.assertNotIn("does not speak", self.prompt())
        silent = self.prompt(["a hand.", "a face."])
        self.assertIn("does not speak", silent)
        self.assertNotIn("Audio", silent)

    def test_each_shot_must_be_described(self):
        for shots in ([], self.SHOTS[:1], [*self.SHOTS, "a third."]):
            with self.assertRaisesRegex(finish.Failure, r"cuts at 1\.54 s: it needs 2 --shot"):
                self.prompt(shots)

    def test_a_vertical_clip_is_asked_for_and_rendered_upright(self):
        for aspect, (w, h) in finish.MOTION.items():
            a, b = (int(x) for x in aspect.split(":"))
            self.assertAlmostEqual(w / h, a / b, delta=0.05)
        with tempfile.TemporaryDirectory() as out:
            server = FakeServer()
            finish.finish_takes(server, ["shaded"], pathlib.Path(out), "a man", None, 6, "480P", "turbo", 7,
                                aspect="9:16", stage=finish.Stage.of(self.SCENE, 7, 6), shots=self.SHOTS)
        self.assertEqual(server.requests[0]["aspect_ratio"], "9:16")
        self.assertIn("[Shot 2] At 00:01.542", server.requests[0]["prompt"])


class FakeServer:
    def __init__(self, fail=()):
        self.fail, self.uploads, self.requests = fail, [], []

    def upload(self, path):
        self.uploads.append(path.name)
        return f"https://files/{path.name}"

    def generate(self, app, request, limit):
        self.requests.append(request)
        if len(self.requests) in self.fail:
            raise finish.Failure("the model refused")
        return {"seed": request["seed"], "timings": {}}, b"video%d" % len(self.requests)


class TakesTest(unittest.TestCase):
    """Several variants on one rented GPU."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = pathlib.Path(temp.name)
        self.photo = self.out / "look.png"

    def run_takes(self, server, names):
        finish.finish_takes(server, names, self.out, "a man", self.photo, 5, "480P", "turbo", 7)

    def test_each_variant_sends_its_own_references(self):
        server = FakeServer()
        self.run_takes(server, ["shaded", "photo", "normal"])
        sent = [(r["reference_video_urls"], r.get("reference_image_urls")) for r in server.requests]
        self.assertEqual(sent, [(["https://files/motion.mp4"], None),
                                (["https://files/motion-bare.mp4"], ["https://files/look.png"]),
                                (["https://files/motion-normal.mp4"], None)])
        self.assertEqual((self.out / "final-normal.mp4").read_bytes(), b"video3")
        self.assertEqual(json.loads((self.out / "final-photo.json").read_text())["variant"], "photo")

    def test_a_clip_is_uploaded_once(self):
        server = FakeServer()
        self.run_takes(server, ["photo", "normal-photo"])
        self.assertEqual(server.uploads, ["motion-bare.mp4", "look.png", "motion-normal-bare.mp4"])

    def test_one_variant_writes_final_mp4(self):
        self.run_takes(FakeServer(), ["shaded"])
        self.assertTrue((self.out / "final.mp4").is_file())

    def test_phrases_move_to_where_h3_speaks_them(self):
        """H3 kept the first phrase in place and held a pause of 0.9 s more before the second."""
        rate, noise = 16_000, random.Random(5)
        phrase = lambda n: [round(9000 * abs(math.sin(i / rate * math.tau * n)) * noise.uniform(-1, 1))
                            for i in range(round(0.8 * rate))]
        one, two, quiet = phrase(2.2), phrase(3.7), lambda s: [0] * round(s * rate)

        def write(name, values):
            with wave.open(str(self.out / name), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(array.array("h", values).tobytes())
            return self.out / name

        take = write("take.wav", quiet(0.5) + one + quiet(0.5) + two + quiet(1.5))
        again = [round(x * 0.5 + noise.gauss(0, 60)) for x in quiet(0.5) + one + quiet(1.4) + two + quiet(0.6)]
        shifts = finish.retime(take, write("h3.wav", again), self.out / "fitted.wav")
        self.assertAlmostEqual(shifts[0], 0.0, delta=0.011)
        self.assertAlmostEqual(shifts[1], 0.9, delta=0.011)
        for (*_, moved, like), shift in zip(finish.placed(take, self.out / "fitted.wav"), shifts):
            self.assertGreater(like, 0.95)
            self.assertAlmostEqual(moved, shift - 1 / 24, delta=0.006)  # the picture runs a frame early
        sound = finish.samples(self.out / "fitted.wav", rate)
        loud = lambda a, b: max(abs(x) for x in sound[round(a * rate):round(b * rate)])
        self.assertGreater(loud(0.6, 1.2), 4000)
        self.assertLess(loud(1.4, 2.6), 50)
        self.assertGreater(loud(2.8, 3.4), 4000)

        with redirect_stdout(io.StringIO()) as said:  # H3 stayed silent
            self.assertEqual(finish.retime(take, write("h3.wav", quiet(4)), self.out / "same.wav"), [0.0])
        self.assertIn("did not speak", said.getvalue())
        babble = [round(4000 * abs(math.sin(i / rate * math.tau * 1.3) * math.sin(i / rate * 9)) * noise.uniform(-1, 1))
                  for i in range(4 * rate)]
        with redirect_stdout(io.StringIO()):  # or made some other sound
            self.assertEqual(finish.retime(take, write("h3.wav", babble), self.out / "same.wav"), [0.0])

    def test_the_result_carries_the_takes_sound_and_keeps_h3s_beside_it(self):
        tone = lambda hz, path, *more: subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"sine={hz}:d=1", *more, path], check=True)
        video, sound = self.out / "v.mp4", self.out / "s.wav"
        tone(300, video, "-f", "lavfi", "-i", "testsrc=s=64x64:r=24:d=2")
        tone(3000, sound)
        server = FakeServer()
        server.generate = lambda app, request, limit: (server.requests.append(request) or {}, video.read_bytes())
        finish.finish_takes(server, ["shaded"], self.out, "a man", None, 5, "480P", "turbo", 7, sound, "<d>hello</d>")
        self.assertIn("<d>hello</d>", server.requests[0]["prompt"])
        self.assertEqual((self.out / "final-h3.mp4").read_bytes(), video.read_bytes())

        def crossings(path):
            pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-t", "0.9", "-f", "s16le", "-ac", "1",
                                  "-ar", "16000", "-"], check=True, capture_output=True).stdout
            samples = struct.unpack(f"<{len(pcm) // 2}h", pcm)
            return sum(a < 0 <= b for a, b in zip(samples, samples[1:])) / (len(samples) / 16000)

        self.assertAlmostEqual(crossings(self.out / "final.mp4"), 3000, delta=150)
        frames = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v", "-show_entries",
                                 "stream=nb_read_packets", "-of", "csv=p=0", self.out / "final.mp4"],
                                check=True, capture_output=True, text=True).stdout
        self.assertEqual(int(frames.strip().strip(",")), 48)

    def test_a_failed_variant_does_not_cost_the_others(self):
        with self.assertRaisesRegex(finish.Failure, "shaded: the model refused"):
            self.run_takes(FakeServer(fail=[1]), ["shaded", "normal"])
        self.assertTrue((self.out / "final-normal.mp4").is_file())
        self.assertFalse((self.out / "final-shaded.mp4").exists())


class GuideTest(unittest.TestCase):
    def test_a_photo_is_never_paired_with_sinews_own_hair(self):
        for name, variant in finish.VARIANTS.items():
            self.assertEqual("--bare" in variant.render_args, variant.photo, name)
        self.assertEqual(len({v.clip for v in finish.VARIANTS.values()}), len(finish.VARIANTS))

    def test_a_portrait_is_padded_to_the_shape_of_the_video(self):
        with tempfile.TemporaryDirectory() as temp:
            for size, aspect in itertools.product(("300x300", "301x777", "900x200"), finish.LOOK_SIZE):
                photo, padded = pathlib.Path(temp, "in.png"), pathlib.Path(temp, "out.png")
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc=s={size}",
                                "-frames:v", "1", photo], check=True)
                finish.widen(photo, padded, aspect)
                header = padded.read_bytes()
                self.assertEqual(struct.unpack(">II", header[16:24]), finish.LOOK_SIZE[aspect], size)


class VariantChoiceTest(unittest.TestCase):
    def test_a_photo_changes_the_default(self):
        self.assertEqual(finish.chosen([], None), ["shaded"])
        self.assertEqual(finish.chosen([], pathlib.Path("face.jpg")), ["photo"])

    def test_a_photo_variant_needs_a_photo(self):
        with self.assertRaisesRegex(finish.Failure, "--look"):
            finish.chosen(["normal", "photo"], None)

    def test_repeats_are_dropped(self):
        self.assertEqual(finish.chosen(["normal", "shaded", "normal"], None), ["normal", "shaded"])


class BudgetTest(unittest.TestCase):
    def test_the_most_a_run_can_cost(self):
        self.assertLessEqual(finish.MAX_USD_PER_HOUR * finish.MINUTES / 60, 1.95)


if __name__ == "__main__":
    unittest.main()
