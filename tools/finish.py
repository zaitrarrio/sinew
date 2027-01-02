#!/usr/bin/env python3
"""Finish a Sinew scene with fastvideo-rs: H3 reference-to-video on a RunPod GPU.

Sinew renders the performance as a short clip. H3 re-creates it as live action, using the
clip as "Video 1" and, if given, a photograph as "Picture 1" for the person's look.

    finish.py scenes/hello.json --prompt "..." --pod                      # rent a GPU, finish, delete it
    finish.py scenes/hello.json --prompt "..." --base https://HOST        # use a running fv-serve (key: FV_KEY)
    finish.py scenes/hello.json --prepare-only                            # only render the motion clip

A take that speaks also needs its sound and its words, in MiniMax's format for dialogue:

    finish.py out/smile.json --prompt "..." --pod --seconds 12 --sound out/smile.wav \\
        --speech "<Subject 1> (S1) says warmly, <d>[English] Nobody wrote this smile.</d>"

For a whole person, --aspect 9:16 suits a standing figure. H3 is told about the body, what is held and every cut, which are
read from the scene. A clip with cuts needs one --shot for each shot, in order, saying what happens and any words:

    finish.py out/keep_the_key.json --prompt "..." --pod --aspect 9:16 --start 13.91 --seconds 12 \\
        --sound out/keep_the_key.wav --shot "a close view of the closed right hand, which opens." \\
        --shot "a view from the waist up. <Subject 1> (S1) says softly, <d>[English] Keep the key.</d>"

--pod needs RUNPOD_API_KEY and FV_REPO, a checkout of zaitrarrio/fastvideo-rs, whose launcher
enforces the price cap, the balance floor and a time limit. Standard library only.
"""
import argparse, array, dataclasses, json, math, mimetypes, os, pathlib, subprocess, sys, time, wave
import urllib.error, urllib.request



class Failure(Exception):
    pass


FPS = 24  # H3's only frame rate
LEAD = 1 / FPS  # seconds by which H3's picture runs ahead of the clip it follows; measured, see ADR-006
# fastvideo-rs sizes reference video per frame, so keep the reference small.
MOTION = {"16:9": (832, 480), "9:16": (480, 832)}
APPS = {"turbo": "minimax/h3-turbo", "max": "minimax/h3-max"}
GPU = "NVIDIA RTX PRO 6000 Blackwell Server Edition"
MAX_USD_PER_HOUR = 2.70
MINUTES = 43  # with the hourly cap, at most $1.94 a run
VOLUME = "bz0ofkfx45"  # fv-weights-h3-ltx-500, EU-RO-1: holds h3-base and h3-ref2va


@dataclasses.dataclass(frozen=True)
class Variant:
    """One way of telling H3 what to take from Sinew."""
    render: str  # the render pass sent as Video 1
    photo: bool  # whether the look comes from a photograph, sent as Picture 1

    # H3 follows the hair and brows it sees over a photograph's, so those guides leave them out.
    @property
    def clip(self):
        return "motion" + ("-normal" if self.render == "normal" else "") + ("-bare" if self.photo else "") + ".mp4"

    @property
    def render_args(self):
        return ["--pass", self.render] + (["--bare"] if self.photo else [])


VARIANTS = {
    "shaded": Variant("beauty", False),
    "photo": Variant("beauty", True),
    "normal": Variant("normal", False),
    "normal-photo": Variant("normal", True),
}
LOOK_SIZE = {"16:9": (1344, 768), "9:16": (768, 1344)}
SOURCES = {
    "beauty": "a 3D previsualisation of the performance, acted by a computer-generated mannequin",
    "normal": "a technical surface-normal pass of the performance, in which every colour is only a code for surface "
              "direction and the black discs in the eyes are the irises, which show the gaze",
}
THINGS = {"key": "a small, worn metal house key with a round head"}  # as in crates/core/src/prop.rs


@dataclasses.dataclass(frozen=True)
class Stage:
    """What a clip shows, as far as H3 has to be told."""
    body: bool = False  # a whole person, and not a head
    holds: tuple = ()  # (hand, thing)
    cuts: tuple = ()  # seconds into the clip

    @classmethod
    def of(cls, scene, start, seconds):
        """Read it from a scene. A cut is a camera key that follows another at once; see `camera` in tools/perform.py."""
        keys, first, cuts = [k[0] for k in scene.get("camera") or []], round(start * FPS), []
        for a, b in zip(keys, keys[1:]):
            frame = math.ceil(b * FPS - 1e-6) - first  # the first one that shows the new shot
            if b - a < 0.005 and 0 < frame < seconds * FPS:
                cuts.append(frame / FPS)
        sides = {"L": "left", "R": "right"}
        return cls(scene.get("body") is not None, tuple((sides[h], t) for h, t in (scene.get("holds") or {}).items()),
                   tuple(cuts))


def clock(t):
    """A time as MiniMax's guide writes it: MM:SS.mmm."""
    ms = round(t * 1000)
    return f"{ms // 60_000:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def direction(name, look, speech="", stage=Stage(), shots=()):
    """The prompt, in the section format H3 was trained on for references.

    `shots` says what happens in each shot, and is needed when there are cuts.
    """
    if (stage.cuts or shots) and len(shots) != len(stage.cuts) + 1:
        cuts = "cuts at " + ", ".join(f"{t:.2f} s" for t in stage.cuts) if stage.cuts else "has no cuts"
        raise Failure(f"this clip {cuts}: it needs {len(stage.cuts) + 1} --shot, not {len(shots)}")
    variant = VARIANTS[name]
    source = SOURCES[variant.render]
    person = "the real person in <Picture 1>, with the same face, hair and skin" if variant.photo else "a real person"
    hair = "hair or bare scalp exactly as in <Picture 1>" if variant.photo else "individual strands of hair"
    bare = " The figure is deliberately hairless and browless: that is a gap to fill, not a look." if variant.photo else ""
    portrait = ("<Picture 1> is a portrait for likeness only. Its crop, pose, expression, clothing and background are "
                "not used.\n" if variant.photo else "")
    identity = ("<Subject 1> (appears in [Shot 1]): fully_preserved - the identity, hair and skin come from <Picture 1>.\n"
                if variant.photo else "")
    task, voice, kept = "reference generation", "", ""
    if speech or any("<d>" in text for text in shots):
        task += " + audio reuse"
        voice = ("<Audio 1> is the synchronized audio track of <Video 1>, the voice of <Subject 1> (S1), and is reused in "
                 "the target video.\n")
        kept = "<Audio 1>: fully_copy - <Audio 1> is reused 1:1 as the target video's complete final audio track.\n"
        speech = f"{speech} The lips, jaw and teeth form every word exactly as <Video 1> does, in time with <Audio 1>.".strip()
    else:
        speech = "<Subject 1> does not speak."
    seen = ", ".join(f"[Shot {i + 1}]" for i in range(len(stage.cuts) + 1))
    identity = identity.replace("[Shot 1]", seen)
    place = "shot size, head position"
    acting, every = "the head turns,", "every head turn, blink, expression and mouth shape"
    moving, folds = "turning the head, blinking, and moving the brows,", "around the eyes and mouth"
    if stage.body:
        place = "shot size, position of the body"
        acting = "the stance, the steps and shifts of weight, the breathing, every arm and hand gesture, the pose of each " \
                 "finger, the head turns,"
        every = "every step, gesture, finger pose, head turn, blink, expression and mouth shape"
        moving = "standing, stepping and breathing, moving the arms, hands and each finger, turning the head, blinking, " \
                 "and moving the brows,"
        folds = "around the eyes and mouth and over the knuckles and palm"
    things, kept_things = "", ""
    for i, (hand, thing) in enumerate(stage.holds):
        label = f"<Subject {3 + i}>"
        things += f"{label} is {THINGS[thing]}, which the figure in <Video 1> has in the {hand} hand.\n"
        kept_things += (f"{label} (appears in {seen}): partially_preserved - its size, shape and place in the {hand} hand are "
                        f"kept at every moment; its surface becomes real metal with fine scratches.\n")
    living = (f"<Subject 1> is a living human being: skin with pores, fine hairs, small blemishes and natural uneven colour, "
              f"moist eyes with real reflections, {hair}, and clothing of real woven fabric with visible texture. <Subject 1> "
              f"performs <Subject 2> exactly in time with <Video 1>, {moving} cheeks, lips and jaw at the same moments and by "
              f"the same amounts, while the skin folds and creases naturally {folds}. The light falls on the face as it would "
              f"on location, with soft shadows and gentle film grain.")
    frames = "the camera framing, camera movement and timing"
    if stage.cuts:
        frames, place = "the camera framing, camera movement, cuts and timing", "cuts, " + place
    if shots:
        lead = f" {living} {speech}"
        says = (f"[Shot {i + 1}] " + (f"At {clock(t)}, the shot cuts to " if t else "The video opens on ") + text
                for i, (t, text) in enumerate(zip((0, *stage.cuts), shots)))
        action = "\n".join(says)
    else:
        lead = ""
        action = (f"[Shot 1] One continuous shot with the framing and slow camera movement of <Video 1>. {living} {speech}")
    return f"""subject_definitions:
<Subject 1> is {person}, filmed by a camera: {look}
<Subject 2> is the acting in <Video 1>: {acting} gaze, blinks, facial expressions, mouth shapes and their timing.
{things}{portrait}<Video 1> is {source}.{bare} It supplies {frames} of the whole video.
{voice}
summary:
[{task}] The target video is live-action footage in which <Subject 1> gives the performance of <Subject 2>, with the framing and timing of <Video 1>. Nothing of the appearance of <Video 1> is used.

retention_analysis:
{identity}<Subject 2> (appears in {seen}): attribute_transfer - {every} is transferred to <Subject 1> at the same moment; the rendered figure's face, skin, hair, clothing, colours and lighting are not.
{kept_things}<Video 1> (framing, camera movement and timing): partially_preserved - the {place}, camera path and timing are kept; its rendered surfaces, colours and lighting are replaced.
{kept}
detailed_description:
The target video is photorealistic live-action footage from a cinema camera. {look}{lead}
{action}

overall_soundscape:
Quiet indoor room tone.

non_diegetic_music:
N/A"""


def call(method, url, key=None, body=None, content_type="application/json", raw=False, timeout=120):
    headers = {"User-Agent": "sinew-finish/1"}
    if key:
        headers["Authorization"] = f"Key {key}"
    data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
    if data is not None:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:
            out = r.read()
    except urllib.error.HTTPError as e:
        raise Failure(f"{method} {url.split('?')[0]} answered {e.code}: {e.read()[:500].decode(errors='replace')}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise Failure(f"{method} {url.split('?')[0]} failed: {e}") from e
    return out if raw else json.loads(out or b"{}")


def patient(what, seconds, attempt, pause):
    """Repeat `attempt` until it returns something, forgiving short network failures."""
    end, misses = time.monotonic() + seconds, 0
    while time.monotonic() < end:
        try:
            result = attempt()
            if result is not None:
                return result
            misses = 0
        except Failure:
            misses += 1
            if misses > 5:
                raise
        time.sleep(pause)
    raise Failure(f"{what} did not finish within {seconds} s")


def motion_frames(seconds, available):
    """Frames to render: a length H3 keeps whole (17n + 5), inside the scene and its 15 s reference limit."""
    limit = min(math.floor(available * FPS + 1e-6), 15 * FPS)
    frames = math.ceil((seconds * FPS - 5) / 17) * 17 + 5
    if frames > limit:
        frames = (limit - 5) // 17 * 17 + 5
    return frames if frames >= 2 * FPS else limit


def chosen(names, photo):
    """The variants to run, in the order asked for."""
    names = list(dict.fromkeys(names)) or ["photo" if photo else "shaded"]
    missing = [n for n in names if VARIANTS[n].photo and not photo]
    if missing:
        raise Failure(f"{', '.join(missing)} needs a photograph: pass --look")
    return names


def with_sound(video, sound, target):
    """Copy `video` to `target` with another soundtrack. The picture keeps its length."""
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video, "-i", sound, "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-af", "apad", "-c:a", "aac", "-b:a", "192k", "-shortest", target], check=True)


def samples(path, rate):
    """A file's sound as 16-bit mono."""
    return array.array("h", subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-vn", "-f", "s16le", "-ac", "1",
                                            "-ar", str(rate), "-"], check=True, capture_output=True).stdout)


def likeness(a, b):
    """Correlation of two equally long stretches, 0 when either is flat."""
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    a, b = [x - ma for x in a], [x - mb for x in b]
    scale = math.sqrt(sum(x * x for x in a) * sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / scale if scale else 0.0


def placed(sound, heard, reach=2.0):
    """Where each phrase of a take's sound is spoken in H3's: (start, end, shift, likeness), in seconds.

    H3 repeats the voice closely but may pause longer before a phrase. Phrases are parted by 0.15 s of silence and
    compared by loudness.
    """
    tick = 0.005
    block = round(16_000 * tick)
    loud = lambda path: [math.sqrt(sum(x * x for x in s[i:i + block]) / block) for s in [samples(path, 16_000)]
                         for i in range(0, len(s) - block + 1, block)]
    take, theirs = loud(sound), loud(heard)
    limit, phrases = max(take, default=0) * 0.03, []
    for i in (i for i, x in enumerate(take) if x > limit):
        if phrases and i - phrases[-1][1] <= 0.15 / tick:
            phrases[-1][1] = i + 1
        else:
            phrases.append([i, i + 1])
    steps, out = round(reach / tick), []
    theirs = [0.0] * steps + theirs + [0.0] * (steps + len(take))
    for a, b in phrases:
        if (b - a) * tick < 0.1:
            continue
        first, last = max(0, a - 10), min(len(take), b + 10)
        fit = lambda k: likeness(take[first:last], theirs[steps + first + k:steps + last + k])
        best = max(range(-steps, steps + 1), key=lambda k: (round(fit(k), 3), -abs(k)))
        out.append((first * tick, last * tick, best * tick, fit(best)))
    return out


def retime(sound, heard, target):
    """Write `sound` with each phrase moved to where H3's lips say it. Returns the shifts from its timing, in seconds."""
    rate, phrases = 48_000, placed(sound, heard)
    # On GPU runs, phrases H3 spoke scored 0.83 to 0.99, and unrelated sound up to 0.76 by chance.
    if not phrases or sum(like > 0.9 for *_, like in phrases) < len(phrases) / 2:
        print("H3 did not speak this take's lines, so its sound keeps its own timing", flush=True)
        phrases = [(0.0, math.inf, 0.0, 1.0)]
    take, before = samples(sound, rate), 0.0
    out, shifts = array.array("h", bytes(2 * (len(take) + 2 * rate))), []
    for start, end, shift, like in phrases:
        shift = shift if like > 0.8 else before  # no clear match: stay with the phrase before
        before = shift
        shifts.append(round(shift, 3))
        a, b = round(start * rate), min(len(take), round(min(end, len(take)) * rate))
        fade, move = rate // 200, round((shift - LEAD) * rate)
        for i in range(a, b):
            if 0 <= i + move < len(out):
                edge = min(1.0, (i - a + 1) / fade, (b - i) / fade)
                out[i + move] = max(-32768, min(32767, out[i + move] + round(take[i] * edge)))
    with wave.open(str(target), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(out.tobytes())
    return shifts


def finish_takes(server, names, out, look, photo, seconds, resolution, tier, seed, sound=None, speech="",
                 aspect="16:9", stage=Stage(), shots=()):
    """Run each variant on `server`. One failure does not cost the others; each result is saved as it arrives.

    H3 speaks the lines again in its own sound, and its lips follow that. With `sound`, the result carries the take's
    own recording, moved phrase by phrase to fit, and H3's version is kept beside it as *-h3.mp4.
    """
    urls, failures = {}, []

    def url(path):
        if path not in urls:
            urls[path] = server.upload(path)
        return urls[path]

    for name in names:
        variant = VARIANTS[name]
        target = out / ("final.mp4" if len(names) == 1 else f"final-{name}.mp4")
        try:
            request = {"prompt": direction(name, look, speech, stage, shots), "duration": seconds, "resolution": resolution,
                       "reference_video_urls": [url(out / variant.clip)], "aspect_ratio": aspect, "seed": seed}
            if variant.photo:
                request["reference_image_urls"] = [url(photo)]
            began = time.monotonic()
            result, video = server.generate(APPS[tier], request, 900)
        except Failure as e:
            failures.append(f"{name}: {e}")
            print(f"variant {failures[-1]}", file=sys.stderr, flush=True)
            continue
        if sound:
            own = target.with_name(f"{target.stem}-h3.mp4")
            own.write_bytes(video)
            fitted = target.with_name(f"{target.stem}-sound.wav")
            shifts = retime(sound, own, fitted)
            with_sound(own, fitted, target)
        else:
            target.write_bytes(video)
        record = {"variant": name, "tier": tier, "seconds_waited": round(time.monotonic() - began, 1),
                  "seed": result.get("seed"), "timings": result.get("timings"), "prompt": request["prompt"],
                  "duration": seconds, "resolution": resolution, **({"sound_shifts": shifts} if sound else {})}
        target.with_suffix(".json").write_text(json.dumps(record, indent=2))
        print(f"wrote {target} after {record['seconds_waited']} s", flush=True)
    if failures:
        raise Failure("; ".join(failures))


def widen(photo, target, aspect="16:9"):
    """Extend a portrait to the video's shape. A tight crop pulls H3's framing in."""
    w, h = LOOK_SIZE[aspect]
    head = round(h * 0.75 / 2) * 2
    source = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                             "-of", "csv=p=0", photo], check=True, capture_output=True, text=True).stdout
    pw, ph = (int(x) for x in source.strip().strip(",").split(","))
    fit = min(w / pw, head / ph)
    iw, ih = (max(2, round(x * fit / 2) * 2) for x in (pw, ph))
    left, top = (w - iw) // 2, h - ih
    if 2 * top > h:  # ffmpeg extends an edge by at most half the picture
        top //= 2
    graph = (f"scale={iw}:{ih},setsar=1,split[a][b];"
             f"[a]pad={w}:{h}:{left}:{top},format=gbrp,fillborders=left={left}:right={w - iw - left}:top={top}:"
             f"bottom={h - ih - top}:mode=smear,"
             f"gblur=sigma=24[back];[back][b]overlay={left}:{top}")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", photo, "-vf", graph, "-frames:v", "1", target], check=True)


class Server:
    def __init__(self, base, key):
        self.base, self.key = base.rstrip("/"), key

    def upload(self, path):
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        slot = call("POST", f"{self.base}/storage/upload/initiate?storage_type=fal-cdn-v3", self.key,
                    {"content_type": kind, "file_name": path.name})
        call("PUT", slot["upload_url"], body=path.read_bytes(), content_type=kind, raw=True, timeout=300)
        return slot["file_url"]

    def generate(self, app, request, limit):
        job = call("POST", f"{self.base}/{app}/reference-to-video", self.key, request)["request_id"]
        print(f"job {job} submitted", flush=True)

        def done():
            status = call("GET", f"{self.base}/{app}/requests/{job}/status", self.key)["status"]
            return True if status == "COMPLETED" else None

        patient(f"job {job}", limit, done, 3)
        result = call("GET", f"{self.base}/{app}/requests/{job}", self.key)
        return result, call("GET", result["video"]["url"], raw=True, timeout=300)


class Pod:
    """A rented GPU that is deleted when the block ends, whatever happens."""

    def __init__(self, repo, minutes):
        self.script = pathlib.Path(repo) / "scripts/serve/runpod-pod.sh"
        if not self.script.is_file():
            raise Failure(f"FV_REPO does not point at fastvideo-rs: {self.script} is missing")
        if not os.environ.get("RUNPOD_API_KEY"):
            raise Failure("RUNPOD_API_KEY is not set")
        self.env = dict(os.environ, FV_SERVE_CONFIG="runpod-h3-ref2v.toml", RUNPOD_GPU_TYPES=GPU,
                        RUNPOD_GPU_MAX_DPH=str(MAX_USD_PER_HOUR), RUNPOD_VOLUME_ID=VOLUME,
                        FV_POD_CAP_S=str(minutes * 60), FV_POD_NAME_PREFIX="sinew-finish")
        self.id = None

    def __enter__(self):
        run = subprocess.run(["bash", self.script, "up"], env=self.env, stdout=subprocess.PIPE, text=True)
        words = run.stdout.split()
        if len(words) >= 2:
            self.id = words[-2]
        if run.returncode or not self.id:
            self.__exit__()
            raise Failure("no pod was created; the launcher's message above says why")
        server = Server(f"https://{self.id}-8000.proxy.runpod.net", words[-1])
        print(f"pod {self.id} created, loading weights", flush=True)

        def ready():
            try:
                with urllib.request.urlopen(urllib.request.Request(
                        f"{server.base}/ping", headers={"User-Agent": "sinew-finish/1"}), timeout=15) as r:
                    return True if r.status == 200 else None
            except (urllib.error.URLError, TimeoutError):
                return None  # the proxy answers 404 and 502 until the server is up

        try:
            patient("loading the model", 1200, ready, 5)
        except BaseException:
            self.__exit__()
            raise
        return server

    def __exit__(self, *_):
        if not self.id:
            return
        for wait in (0, 5, 20):
            time.sleep(wait)
            if subprocess.run(["bash", self.script, "down", self.id], env=self.env).returncode == 0:
                self.id = None
                return
        print(f"WARNING: pod {self.id} could not be deleted. Delete it in the RunPod console now.", file=sys.stderr)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("scene", type=pathlib.Path)
    p.add_argument("--prompt", default="", help="the look: person, wardrobe, light, lens, place")
    p.add_argument("--look", type=pathlib.Path, help="photograph of the person, sent as Picture 1")
    p.add_argument("--sound", type=pathlib.Path, help="the take's speech: H3 hears it, and the result carries it")
    p.add_argument("--speech", default="", help="who says what and how, with the words as <d>[English] ...</d>")
    p.add_argument("--shot", dest="shots", action="append", default=[],
                   help="what happens in a shot, with any words as in --speech; once per shot when the scene cuts")
    p.add_argument("--try", dest="variants", action="append", choices=VARIANTS, default=[],
                   help="what H3 is given; repeat to compare several on one GPU")
    p.add_argument("--start", type=float, default=0, help="seconds into the scene")
    p.add_argument("--seconds", type=int, default=5, help="5 to 15")
    p.add_argument("--resolution", choices=["480P", "768P"], default="768P")
    p.add_argument("--aspect", choices=MOTION, default="16:9")
    p.add_argument("--tier", choices=APPS, default="turbo", help="max is slower: 49 passes instead of 4")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--out", type=pathlib.Path)
    p.add_argument("--sinew", default="target/release/sinew")
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--pod", action="store_true", help="rent a RunPod GPU for this run")
    where.add_argument("--base", help="address of a running fv-serve")
    where.add_argument("--prepare-only", action="store_true")
    p.add_argument("--minutes", type=int, default=MINUTES, help="hard time limit for the pod")
    p.add_argument("--yes", action="store_true", help="do not ask before renting")
    a = p.parse_args()
    if not a.prompt and not a.prepare_only:
        p.error("--prompt is required")
    if not 5 <= a.seconds <= 15:
        p.error("--seconds must be from 5 to 15")
    if a.look and not a.look.is_file():
        p.error(f"{a.look} does not exist")
    if a.sound and not a.sound.is_file():
        p.error(f"{a.sound} does not exist")
    speaks = bool(a.speech) or any("<d>" in text for text in a.shots)
    if bool(a.sound) != speaks and not a.prepare_only:
        p.error("--sound goes together with words, in --speech or in a --shot")
    names = chosen(a.variants, a.look)
    out = a.out or pathlib.Path("out") / f"{a.scene.stem}-h3"
    out.mkdir(parents=True, exist_ok=True)

    # Everything that can fail for free happens before a GPU is rented.
    scene = json.loads(a.scene.read_text())
    left = scene["duration"] - a.start
    if left < 2:
        raise Failure("H3 needs at least 2 seconds of motion after --start")
    seconds = min(a.seconds, max(5, math.ceil(left)))
    stage = Stage.of(scene, a.start, seconds)
    if a.prompt:
        for name in names:
            prompt = direction(name, a.prompt, a.speech, stage, a.shots)
            (out / f"prompt-{name}.txt").write_text(prompt)
    sound = None
    if a.sound:
        sound = out / "sound.wav"  # from --start on
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(round(a.start * FPS) / FPS), "-i", a.sound,
                        sound], check=True)
    for variant in {VARIANTS[n].clip: VARIANTS[n] for n in names}.values():
        motion, silent = out / variant.clip, out / f"silent-{variant.clip}"
        subprocess.run([a.sinew, "render", a.scene, "-o", silent if a.sound else motion, "--fps", str(FPS), "--quality", "live",
                        "--width", str(MOTION[a.aspect][0]), "--height", str(MOTION[a.aspect][1]), "--start", str(round(a.start * FPS)),
                        "--count", str(motion_frames(seconds, left)), *variant.render_args], check=True)
        if a.sound:
            with_sound(silent, sound, motion)
        print(f"motion reference: {motion}", flush=True)
    look = out / "look.png"
    if any(VARIANTS[n].photo for n in names):
        widen(a.look, look, a.aspect)
    if a.prepare_only:
        return

    def finish(server):
        finish_takes(server, names, out, a.prompt, look, seconds, a.resolution, a.tier, a.seed, sound,
                     a.speech, a.aspect, stage, a.shots)

    if a.base:
        finish(Server(a.base, os.environ.get("FV_KEY", "")))
        return
    pod = Pod(os.environ.get("FV_REPO", ""), a.minutes)
    most = MAX_USD_PER_HOUR * a.minutes / 60
    print(f"This rents one {GPU} on RunPod for at most {a.minutes} minutes: ${most:.2f} at the ${MAX_USD_PER_HOUR:.2f}/hr cap.")
    if not a.yes and input("Rent it? [y/N] ").strip().lower() != "y":
        raise Failure("nothing was rented")
    with pod as server:
        finish(server)


if __name__ == "__main__":
    try:
        main()
    except (Failure, subprocess.CalledProcessError) as e:
        sys.exit(f"error: {e}")
