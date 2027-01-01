#!/usr/bin/env python3
"""Compile a take, a short program of directed lines, into a Sinew scene and its speech (ADR-007).

    perform.py takes/smile.py -o out                    # out/smile.json and out/smile.wav
    perform.py takes/smile.py -o out --voice espeak     # robotic, but needs no model
    perform.py takes/drama.py --script                  # the lines and their direction, for recording
    perform.py takes/drama.py --voice recorded:FOLDER   # performed to those recordings

A take is a Python file with a function `take(voice)` that returns a `Take`. It runs as a program, so only
run takes you trust.
"""
import argparse, json, math, pathlib, random, re, runpy, sys, wave

import voice as voices

RATE = 60  # curve samples per second, before they are reduced to keys
RISE, FALL = 0.015, 0.050  # seconds a muscle takes to respond; `activate` in crates/core/src/muscles.rs

# Mouth shape for each kind of sound: muscle -> activation. Set by eye.
VISEMES = {
    "closed": {"masseter": 0.50, "orbicularis_oris_marginal": 0.60},  # a harder bite lets go too late
    "lip_teeth": {"levator_labii": 0.40, "orbicularis_oris_inner": 0.22, "digastric": 0.08},
    "tongue_teeth": {"digastric": 0.20, "depressor_labii": 0.22},
    "alveolar": {"digastric": 0.15, "depressor_labii": 0.20, "risorius": 0.12},
    "sibilant": {"digastric": 0.07, "depressor_labii": 0.32, "risorius": 0.28, "levator_labii": 0.12},
    "postalveolar": {"digastric": 0.10, "incisivus": 0.55, "depressor_labii": 0.22},
    "velar": {"digastric": 0.22, "depressor_labii": 0.10},
    "r": {"digastric": 0.14, "incisivus": 0.38, "orbicularis_oris_peripheral": 0.18},
    "w": {"digastric": 0.08, "orbicularis_oris_peripheral": 0.75, "incisivus": 0.15},
    "open": {"digastric": 0.62, "depressor_labii": 0.22},
    "open_mid": {"digastric": 0.44, "depressor_labii": 0.20, "risorius": 0.12},
    "mid": {"digastric": 0.30, "depressor_labii": 0.15},
    "spread": {"digastric": 0.16, "risorius": 0.42, "depressor_labii": 0.22, "levator_labii": 0.10},
    "round_open": {"digastric": 0.46, "incisivus": 0.45},
    "round": {"digastric": 0.24, "incisivus": 0.40, "orbicularis_oris_peripheral": 0.45},
    "round_tight": {"digastric": 0.12, "orbicularis_oris_peripheral": 0.80, "incisivus": 0.20},
    "rest": {},
}
SEALS = {"closed", "lip_teeth"}  # shapes that effort must not open
# How hard a shape holds out against its neighbours. Lips must meet on p, b and m.
INSISTENCE = {"closed": 6.0, "lip_teeth": 4.0, "w": 2.5, "round_tight": 2.0, "postalveolar": 1.8, "velar": 0.5,
              "alveolar": 0.7, "mid": 0.8, "rest": 0.6}
# How far a shape spreads beyond its sound. Closures are quick, or a short vowel between two would never open.
REACH = {"closed": 0.8}
SOUNDS = {  # IPA symbol -> shape, or the two shapes a diphthong glides between
    **dict.fromkeys("pbm", "closed"), **dict.fromkeys("fv", "lip_teeth"), **dict.fromkeys("θð", "tongue_teeth"),
    **dict.fromkeys("tdnlɾ", "alveolar"), **dict.fromkeys("sz", "sibilant"), **dict.fromkeys("ʃʒ", "postalveolar"),
    **dict.fromkeys(["tʃ", "dʒ"], "postalveolar"), **dict.fromkeys("kɡgŋhʔ", "velar"), **dict.fromkeys("ɹrɚɜ", "r"),
    "w": "w", "j": "spread", "i": "spread", **dict.fromkeys("ɑaɒ", "open"), **dict.fromkeys("æɛeʌ", "open_mid"),
    **dict.fromkeys("ɐəɪᵻ", "mid"), "ɔ": "round_open", **dict.fromkeys("oʊ", "round"), "u": "round_tight",
    "aɪ": ("open", "spread"), "eɪ": ("open_mid", "spread"), "ɔɪ": ("round_open", "spread"),
    "aʊ": ("open", "round_tight"), "oʊ": ("round", "round_tight"),
}
# Expressions after the FACS prototypes, such as joy = 6 + 12 and sadness = 1 + 4 + 15. Strengths set by eye.
FEELINGS = {
    "neutral": {},
    "warm": {"zygomaticus_major": 0.42, "orbicularis_oculi_orbital": 0.38, "levator_anguli_oris": 0.12},
    "joy": {"zygomaticus_major": 0.85, "orbicularis_oculi_orbital": 0.65, "levator_labii": 0.22, "digastric": 0.10},
    "wry": {"zygomaticus_major_L": 0.55, "levator_anguli_oris_L": 0.45, "buccinator_L": 0.25,
            "frontalis_lateral_R": 0.45, "orbicularis_oculi_orbital_L": 0.20},
    "sad": {"frontalis_medial": 0.75, "corrugator": 0.40, "depressor_anguli_oris": 0.42, "mentalis": 0.25},
    "anger": {"corrugator": 0.90, "procerus": 0.50, "levator_palpebrae": 0.35, "orbicularis_oris_marginal": 0.55,
              "nasalis_alar": 0.40},
    "fear": {"frontalis_medial": 0.85, "frontalis_lateral": 0.50, "corrugator": 0.45, "levator_palpebrae": 0.75,
             "risorius": 0.40, "digastric": 0.15},
    "surprise": {"frontalis_medial": 0.90, "frontalis_lateral": 0.90, "levator_palpebrae": 0.60, "digastric": 0.45},
    "disgust": {"levator_labii_alaeque_nasi": 0.75, "depressor_anguli_oris": 0.30, "corrugator": 0.30},
    "thinking": {"corrugator": 0.28, "frontalis_lateral_L": 0.25, "orbicularis_oris_marginal": 0.30,
                 "buccinator_R": 0.25},
}
STRESS = {"frontalis_medial": 0.32, "frontalis_lateral": 0.38, "levator_palpebrae": 0.20}
MOUTH = {muscle for shape in VISEMES.values() for muscle in shape}
CORNERS = {"zygomaticus_major", "levator_anguli_oris", "depressor_anguli_oris", "buccinator"}
MIDLINE = {"procerus", "mentalis", "digastric", "masseter"}


class Failure(Exception):
    pass


def ease(a, b, t):
    """0 before a, 1 after b, smooth between: the curve Sinew draws between keys."""
    u = min(1.0, max(0.0, (t - a) / (b - a))) if b > a else float(t >= b)
    return u * u * (3 - 2 * u)


def bump(a, b, c, d, t):
    """Rise from a to b, hold, fall from c to d."""
    return ease(a, b, t) * (1 - ease(c, d, t))


def follow(moves, t):
    """Value of a track of (time, seconds to get there, values), each move starting at its time."""
    now = moves[0][2]
    for start, over, goal in moves[1:]:
        if start > t:
            break
        k = ease(start, start + over, t)
        now = [n + (g - n) * k for n, g in zip(now, goal)]
    return now


def drive(curve):
    """What to ask of a muscle so that it follows the curve, despite its slow response."""
    now, out = curve[0], [curve[0]]
    for want in curve[1:]:
        keep = math.exp(-1 / RATE / (RISE if want > now else FALL))
        ask = min(1.0, max(0.0, (want - now * keep) / (1 - keep)))
        now = ask + (now - ask) * keep
        out.append(ask)
    return out[1:] + out[-1:]


def reduce(curve, tolerance):
    """The fewest [time, value] keys whose eased segments stay within `tolerance` of the curve."""
    keep, todo = {0, len(curve) - 1}, [(0, len(curve) - 1)]
    while todo:
        a, b = todo.pop()
        miss = [abs(curve[i] - curve[a] - (curve[b] - curve[a]) * ease(a, b, i)) for i in range(a + 1, b)]
        if miss and max(miss) > tolerance:
            worst = a + 1 + miss.index(max(miss))
            keep.add(worst)
            todo += [(a, worst), (worst, b)]
    return [[round(i / RATE, 4), round(curve[i], 4)] for i in sorted(keep)]


class Take:
    """A performance under construction. Each call acts at the current time; `say` and `hold` move it on."""

    def __init__(self, voice, fps=24, seed=1, hair=None, identity=None):
        self.voice, self.fps, self.seed = voice, fps, seed
        self.hair, self.identity = hair or {}, identity or []
        self.pcm = bytearray()
        self.feelings = [(0.0, 0.0, {})]  # (time, seconds, muscles)
        self.looks, self.turns = [(0.0, 0.0, (0.0, 0.0))], [(0.0, 0.0, (0.0, 0.0, 0.0))]
        self.shots, self.stresses, self.breaths = [], [], []
        self.mouth, self.lines = [], []  # (start, end, viseme, effort) and (start, end)
        self.script = []

    @property
    def now(self):
        return len(self.pcm) / 2 / self.voice.rate

    def feel(self, name, amount=1.0, over=0.45):
        """Move into an expression over `over` seconds."""
        if name not in FEELINGS:
            raise Failure(f"unknown feeling {name!r}; try {', '.join(FEELINGS)}")
        self.feelings.append((self.now, over, {m: x * amount for m, x in FEELINGS[name].items()}))
        return self

    def look(self, yaw=0.0, pitch=0.0):
        """Look somewhere, in degrees: yaw to the character's left, pitch up. The head follows part of the way."""
        self.looks.append((self.now, 0.05, (yaw, pitch)))
        return self

    def head(self, twist=0.0, lean=0.0, bend=0.0, over=0.6):
        """Turn the head, in degrees, on top of whatever gaze and speech do to it."""
        self.turns.append((self.now, over, (twist, lean, bend)))
        return self

    def camera(self, orbit=0.0, elevation=0.0, distance=70.0):
        """Set a camera key. The camera glides from each key to the next."""
        if self.shots and self.shots[-1][0] == round(self.now, 4):
            self.shots.pop()
        self.shots.append([round(self.now, 4), orbit, elevation, distance])
        return self

    def hold(self, seconds):
        """Do nothing, in character."""
        self.pcm += bytes(2 * round(seconds * self.voice.rate))
        return self

    def say(self, line, breath=0.35, direct="", effort=1.0):
        """Speak. *Starred* words are stressed with the brow and head.

        `direct` tells whoever records the line how to play it, and so do sounds in brackets, such as [Sigh];
        both only reach the script. `effort` opens the mouth further for a shout, or less for a whisper.
        """
        self.script.append({"line": line.replace("*", ""), "direct": direct})
        line = re.sub(r"\[[^\]]*\]\s*", "", line)
        text, starred = "", []
        for i, part in enumerate(re.split(r"\*([^*]+)\*", line)):
            if "*" in part:
                raise Failure(f"unmatched * in {line!r}")
            if i % 2:
                starred.append((len(text), len(text) + len(part)))
            text += part
        if breath:
            self.breaths.append((self.now, breath))
            self.hold(breath)
        start, speech = self.now, self.voice.say(text, starred)
        if not speech.phones:
            raise Failure(f"the voice said nothing for {line!r}")
        quiet = None
        for a, b, sound in speech.phones:
            if quiet is not None and a - quiet > 0.08:
                self.mouth.append((start + quiet, start + a, "rest", 1.0))
            quiet = b
            plain = sound.strip("ˈˌː").replace("ː", "")
            shape = SOUNDS.get(plain) or SOUNDS.get(plain[:1]) or "mid"
            if isinstance(shape, tuple):
                cut = a + (b - a) * 0.55
                self.mouth += [(start + a, start + cut, shape[0], effort), (start + cut, start + b, shape[1], effort)]
            else:
                self.mouth.append((start + a, start + b, shape, 1.0 if shape in SEALS else effort))
        self.stresses += [start + at for at in speech.stresses]
        self.lines.append((start + speech.phones[0][0], start + quiet))
        self.pcm += speech.pcm
        return self

    def _speech(self, t):
        """Mouth muscles for speech, and how much the character is talking, 0 to 1.

        Every sound pulls on the mouth, most at its own moment, after Cohen and Massaro (1993).
        """
        talking = max((bump(a - 0.12, a, b, b + 0.16, t) for a, b in self.lines), default=0.0)
        total, pull = 0.0, {}
        if talking:
            for a, b, shape, effort in self.mouth:
                if a - 0.25 < t < b + 0.25:
                    middle, half = (a + b) / 2 - 0.02, max((b - a) / 2, 0.03)  # lips lead the sound a little
                    away = (t - middle) / (half * REACH.get(shape, 1.15))
                    weight = INSISTENCE.get(shape, 1.0) * math.exp(-away * away)
                    total += weight
                    for muscle, x in VISEMES[shape].items():
                        pull[muscle] = pull.get(muscle, 0.0) + weight * x * effort
        return {m: x / total * talking for m, x in pull.items()} if total > 1e-9 else {}, talking

    def _feeling(self, t):
        now = {}
        for start, over, goal in self.feelings:
            if start > t:
                break
            k = ease(start, start + over, t)
            now = {m: now.get(m, 0.0) * (1 - k) + goal.get(m, 0.0) * k for m in now | goal}
        return now

    def _blinks(self, length, rng):
        """Blink as lines end and eyes jump, and every few seconds besides."""
        jumps = [b[0] for a, b in zip(self.looks, self.looks[1:]) if math.dist(a[2], b[2]) > 9]
        out, last = [], 0.0
        for cue in sorted([end + 0.05 for _, end in self.lines] + jumps) + [length]:
            while cue - last > 3.4:
                last += rng.uniform(2.0, 3.2)
                out.append(last)
            if cue - last > 0.9 or (not out and cue > 0.3):
                out.append(cue)
                last = cue
        return [round(t, 3) for t in out if t < length - 0.2]

    def _curves(self, count, length, rng):
        """Every muscle and angle, sampled RATE times a second."""
        phase = [rng.uniform(0, math.tau) for _ in range(6)]
        darts, t = [(0.0, 0.0, (0.0, 0.0))], 0.4
        while t < length:  # eyes are never quite still
            darts.append((t, 0.05, (rng.uniform(-1.3, 1.3), rng.uniform(-0.8, 0.8))))
            t += rng.uniform(0.35, 1.1)
        trailing = [(start + 0.10, 0.55, goal) for start, _, goal in self.looks]
        trailing[0] = self.looks[0]
        muscles, angles = {}, {k: [] for k in ("twist", "lean", "bend", "yaw", "pitch")}
        for i in range(count):
            t = i / RATE
            speech, talking = self._speech(t)
            face = self._feeling(t)
            for m in face:  # speech owns the lips while it lasts
                base = m.removesuffix("_L").removesuffix("_R")
                face[m] *= 1 - talking * (0.75 if base in MOUTH else 0.45 if base in CORNERS else 0.0)
            nod = 0.0
            add = [speech]
            for at in (s + 0.08 for s in self.stresses):
                k = bump(at - 0.14, at + 0.03, at + 0.10, at + 0.48, t)
                nod += 3.6 * k - 1.3 * bump(at - 0.32, at - 0.16, at - 0.14, at, t)
                add.append({m: x * k for m, x in STRESS.items()})
            for at, size in self.breaths:
                k = bump(at, at + size * 0.7, at + size * 0.8, at + size + 0.1, t)
                nod -= 1.4 * k
                add.append({"nasalis_alar": 0.35 * k, "digastric": 0.10 * k})
            for layer in add:
                for m, x in layer.items():
                    face[m] = face.get(m, 0.0) + x
            for m, x in face.items():
                muscles.setdefault(m, [0.0] * count)[i] = min(1.0, max(0.0, x))

            yaw, pitch = follow(self.looks, t)
            dart = follow(darts, t)
            late = [0.35 * x for x in follow(trailing, t)]
            twist, lean, bend = follow(self.turns, t)
            sway = lambda hz, k: math.sin(math.tau * hz * t + phase[k]) * (1 + 0.9 * talking)
            angles["twist"].append(twist + late[0] + 0.9 * sway(0.13, 0) + 0.5 * sway(0.31, 1))
            angles["lean"].append(lean + 0.7 * sway(0.11, 2) + 0.4 * sway(0.27, 3))
            angles["bend"].append(bend - late[1] + nod + 0.5 * sway(0.17, 4) + 0.35 * sway(0.43, 5))
            angles["yaw"].append(yaw - late[0] + dart[0])
            angles["pitch"].append(pitch - late[1] + dart[1])
        return muscles, angles

    def compile(self):
        """The scene, ready for `sinew render`. Compiling again gives the same scene."""
        frames = math.ceil(round(self.now * self.fps, 6))
        if not frames:
            raise Failure("the take is empty")
        length, rng = frames / self.fps, random.Random(self.seed)
        count = math.ceil(length * RATE) + 1
        muscles, angles = self._curves(count, length, rng)
        # A two-sided and a one-sided feeling can use the same muscle. Work in sides and keep the stronger.
        sides = {}
        for m, curve in sorted(muscles.items()):
            if m in MIDLINE or m in MOUTH or m.endswith(("_L", "_R")):
                gains = {m: 1.0}
            else:
                skew = rng.uniform(-0.10, 0.10)  # no face is symmetrical
                gains = {f"{m}_L": 1 + skew, f"{m}_R": 1 - skew}
            for side, gain in gains.items():
                old = sides.get(side, [0.0] * count)
                sides[side] = [max(o, min(1.0, x * gain)) for o, x in zip(old, curve)]
        return {
            "version": 1, "fps": self.fps, "duration": length, "identity": self.identity, "hair": self.hair,
            "blinks": self._blinks(length, rng),
            "muscles": {m: reduce(drive(c), 0.006) for m, c in sorted(sides.items()) if max(c) >= 0.01},
            "head": {k: reduce(angles[k], 0.05) for k in ("twist", "lean", "bend")},
            "gaze": {k: reduce(angles[k], 0.10) for k in ("yaw", "pitch")},
            "camera": self.shots or [[0.0, 0.0, 0.0, 70.0]],
        }

    def write(self, stem):
        """Write `stem`.json and `stem`.wav, equally long."""
        scene = self.compile()
        stem.parent.mkdir(parents=True, exist_ok=True)
        stem.with_suffix(".json").write_text(json.dumps(scene, separators=(",", ":")))
        size = 2 * round(scene["duration"] * self.voice.rate)
        with wave.open(str(stem.with_suffix(".wav")), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.voice.rate)
            w.writeframes(bytes(self.pcm[:size]).ljust(size, b"\0"))
        return scene


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("take", type=pathlib.Path)
    p.add_argument("-o", "--out", type=pathlib.Path, default=pathlib.Path("out"), help="folder to write to")
    p.add_argument("--voice", default="kokoro", help="kokoro, kokoro:af_heart, espeak or recorded:FOLDER")
    p.add_argument("--script", action="store_true", help="only print the lines and their direction, as JSON")
    a = p.parse_args()
    if not a.take.is_file():
        raise Failure(f"{a.take} does not exist")
    direct = runpy.run_path(str(a.take)).get("take")
    if not callable(direct):
        raise Failure(f"{a.take} has no function take(voice)")
    take = direct(voices.Espeak() if a.script else voices.load(a.voice))
    if not isinstance(take, Take):
        raise Failure(f"take(voice) in {a.take} must return its Take")
    if a.script:
        print(json.dumps(take.script, indent=2, ensure_ascii=False))
        return
    stem = a.out / a.take.stem
    scene = take.write(stem)
    keys = sum(map(len, scene["muscles"].values()))
    print(f"wrote {stem}.json and .wav: {scene['duration']:.2f} s, {len(scene['muscles'])} muscle tracks, {keys} keys")


if __name__ == "__main__":
    sys.modules["perform"] = sys.modules["__main__"]  # a take's `from perform import Take` means this module
    try:
        main()
    except (Failure, voices.Failure) as e:
        sys.exit(f"error: {e}")
