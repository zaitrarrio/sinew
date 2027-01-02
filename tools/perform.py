#!/usr/bin/env python3
"""Compile a take, a short program of directed lines, into a Sinew scene and its speech (ADR-007).

    perform.py takes/smile.py -o out                    # out/smile.json and out/smile.wav
    perform.py takes/smile.py -o out --voice espeak     # robotic, but needs no model
    perform.py takes/drama.py --script                  # the lines and their direction, for recording
    perform.py takes/key_brave.py --score               # what happens when, to check a take by reading
    perform.py takes/drama.py --voice recorded:FOLDER   # performed to those recordings

A take is a Python file with a function `take(voice)` that returns a `Take`. It runs as a program, so only
run takes you trust.
"""
import argparse, itertools, json, math, pathlib, random, re, runpy, sys, wave

import posture
import voice as voices
from posture import Failure, ease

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
# How much of a hidden feeling still shows. These muscles are hard to control at will (Ekman and Friesen).
LEAKS = {"frontalis_medial": 0.85, "corrugator": 0.75, "procerus": 0.7, "levator_palpebrae": 0.7, "mentalis": 0.6,
         "orbicularis_oculi_orbital": 0.5, "depressor_anguli_oris": 0.3}
LEAK = 0.15
POSED = {"orbicularis_oculi_orbital": 0.2}  # a put-on smile does not reach the eyes
# Short involuntary actions: muscle, or head angle in degrees -> (seconds, value) keys. Set by eye.
REACTIONS = {
    "swallow": {"orbicularis_oris_marginal": [(0, 0), (0.15, 0.45), (0.40, 0.40), (0.70, 0)],
                "mentalis": [(0.05, 0), (0.25, 0.55), (0.45, 0.35), (0.80, 0)],
                "masseter": [(0, 0), (0.15, 0.3), (0.5, 0.3), (0.7, 0)],
                "bend": [(0, 0), (0.22, 2.2), (0.48, -1.2), (0.95, 0)]},
    "flinch": {"orbicularis_oculi_orbital": [(0, 0), (0.09, 0.75), (0.30, 0.45), (0.90, 0)],
               "orbicularis_oculi_palpebral": [(0, 0), (0.08, 0.65), (0.22, 0.25), (0.60, 0)],
               "corrugator": [(0, 0), (0.10, 0.65), (0.45, 0.40), (1.20, 0)],
               "risorius": [(0, 0), (0.10, 0.35), (0.60, 0)],
               "bend": [(0, 0), (0.14, -4.0), (0.50, -2.0), (1.30, 0)],
               "twist": [(0, 0), (0.14, 3.0), (0.50, 1.5), (1.30, 0)]},
    "almost_speak": {"digastric": [(0, 0), (0.22, 0.24), (0.55, 0.20), (0.75, 0)],
                     "depressor_labii": [(0, 0), (0.22, 0.18), (0.55, 0.12), (0.72, 0)],
                     "nasalis_alar": [(0, 0), (0.25, 0.35), (0.60, 0)],
                     "frontalis_medial": [(0, 0), (0.25, 0.30), (0.80, 0.10), (1.40, 0)],
                     "orbicularis_oris_marginal": [(0.62, 0), (0.85, 0.50), (1.10, 0.35), (1.60, 0)],
                     "bend": [(0, 0), (0.30, -1.8), (0.95, 1.2), (1.60, 0)]},
    "tremble": {"mentalis": [(0, 0), *((0.12 + i * 0.075, 0.5 if i % 2 else 0.2) for i in range(20)), (1.9, 0)],
                "depressor_anguli_oris": [(0, 0), (0.3, 0.3), (1.5, 0.3), (1.9, 0)]},
    "gasp": {"digastric": [(0, 0), (0.12, 0.38), (0.45, 0.25), (0.90, 0)],
             "nasalis_alar": [(0, 0), (0.12, 0.5), (0.60, 0)],
             "levator_palpebrae": [(0, 0), (0.10, 0.6), (0.50, 0.3), (1.10, 0)],
             "frontalis_medial": [(0, 0), (0.12, 0.45), (0.60, 0.2), (1.20, 0)],
             "bend": [(0, 0), (0.18, -2.5), (1.10, 0)]},
    "scoff": {"levator_anguli_oris_L": [(0, 0), (0.12, 0.6), (0.50, 0.35), (0.95, 0)],
              "levator_labii_alaeque_nasi_L": [(0, 0), (0.12, 0.35), (0.60, 0)],
              "nasalis_alar": [(0, 0), (0.10, 0.5), (0.45, 0)],
              "bend": [(0, 0), (0.16, -3.0), (0.50, 1.0), (1.00, 0)],
              "twist": [(0, 0), (0.25, 2.5), (1.00, 0)]},
    "clench": {"masseter": [(0, 0), (0.15, 0.8), (0.70, 0.8), (1.00, 0)],
               "orbicularis_oris_marginal": [(0, 0), (0.15, 0.6), (0.70, 0.5), (1.10, 0)],
               "nasalis_alar": [(0, 0), (0.20, 0.35), (0.90, 0)]},
    "close_eyes": {"orbicularis_oculi_palpebral": [(0, 0), (0.28, 1.0), (1.10, 1.0), (1.50, 0)],
                   "corrugator": [(0.10, 0), (0.45, 0.25), (1.00, 0.2), (1.50, 0)],
                   "bend": [(0, 0), (0.45, 2.5), (1.10, 2.0), (1.80, 0)]},
    "nod": {"bend": [(0, 0), (0.18, 5.0), (0.42, -1.0), (0.62, 2.0), (0.90, 0)]},
    "shake": {"twist": [(0, 0), (0.20, 6.0), (0.50, -6.0), (0.78, 3.5), (1.10, 0)]},
    "shrug": {"frontalis_medial": [(0, 0), (0.25, 0.35), (0.80, 0.30), (1.30, 0)],
              "frontalis_lateral": [(0, 0), (0.25, 0.45), (0.80, 0.40), (1.30, 0)],
              "depressor_anguli_oris": [(0, 0), (0.28, 0.40), (0.80, 0.35), (1.30, 0)],
              "mentalis": [(0, 0), (0.28, 0.35), (0.80, 0.30), (1.20, 0)],
              "lean": [(0, 0), (0.35, 5.0), (0.85, 4.5), (1.50, 0)]},
    "sigh": {"nasalis_alar": [(0, 0), (0.55, 0.35), (0.95, 0)],
             "digastric": [(0.90, 0), (1.15, 0.16), (1.80, 0.06), (2.20, 0)],
             "orbicularis_oculi_palpebral": [(0.90, 0), (1.25, 0.22), (1.90, 0.15), (2.50, 0)],
             "bend": [(0, 0), (0.75, -2.0), (1.00, -1.8), (2.00, 3.0), (2.90, 0)]},
}
ANGLES = {"twist", "lean", "bend"}
STRESS = {"frontalis_medial": 0.32, "frontalis_lateral": 0.38, "levator_palpebrae": 0.20}
MOUTH = {muscle for shape in VISEMES.values() for muscle in shape}
CORNERS = {"zygomaticus_major", "levator_anguli_oris", "depressor_anguli_oris", "buccinator"}
MIDLINE = {"procerus", "mentalis", "digastric", "masseter"}


def side(muscle):
    """A muscle's name without its side."""
    return muscle.removesuffix("_L").removesuffix("_R")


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


def along(keys, t):
    """Value of eased (time, value) keys; the first and last values hold outside them."""
    if t <= keys[0][0]:
        return keys[0][1]
    for (a, x), (b, y) in zip(keys, keys[1:]):
        if t < b:
            return x + (y - x) * ease(a, b, t)
    return keys[-1][1]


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
    """A performance under construction. Each call acts at the current time; `say`, `hold` and `listen` move it on."""

    def __init__(self, voice, fps=24, seed=1, hair=None, identity=None, body=False, holds=None):
        self.voice, self.fps, self.seed = voice, fps, seed
        self.hair, self.identity = hair or {}, identity or []
        self.pcm = bytearray()
        self.feelings = [(0.0, 0.0, {})]  # (time, seconds, muscles)
        self.looks, self.turns = [(0.0, 0.0, (0.0, 0.0))], [(0.0, 0.0, (0.0, 0.0, 0.0))]
        self.shots, self.stresses, self.breaths = [], [], []
        self.mouth, self.lines = [], []  # (start, end, viseme, effort) and (start, end)
        self.script, self.beats, self.events = [], [], []  # events: (time, call, what), for people to read
        self.masks, self.hiding = [(0.0, 0.0, {})], [(0.0, 0.0, (0.0,))]  # what is put on, and how firmly
        self.reactions, self.listens, self.stares = [], [], []
        self.cue = None  # the time of the cue that is running, if one is
        # `body` is True for the average person, or the name of a build.
        self.whole, self.holds, cast = bool(body), dict(holds or {}), {}
        if isinstance(body, str):
            cast = posture.pick("body", body, posture.BUILDS)
            own, theirs = self.identity, cast["identity"]
            self.identity = [round(a + b, 4) for a, b in itertools.zip_longest(theirs, own, fillvalue=0.0)]
        self.build = cast.get("build", {})
        self.frames = posture.frames(self.build)
        if self.holds:
            self._needs_body("holds")
        for hand, thing in self.holds.items():
            if hand not in ("L", "R"):
                raise Failure(f"holds: {hand!r}; a hand is L or R")
            posture.pick("thing", thing, dict.fromkeys(posture.THINGS))
        self.channels = {}  # body channel -> moves, as for `follow`
        self.stances, self.fronts = [(0.0, 0.0, {})], [(0.0, 0.0, {})]  # what feelings and masks do to the body
        self.busy = {(part, side): [(0.0, 0.0, (0.0,))] for part in ("arm", "hand") for side in "LR"}
        self.steps, self.spot, self.aims, self.frame = [], (0.0, 0.0), [], self.frames["face"]

    @property
    def now(self):
        return len(self.pcm) / 2 / self.voice.rate if self.cue is None else self.cue

    def _note(self, call, what):
        self.events.append((self.now, call, what))
        return self

    def _moves_time(self, call):
        if self.cue is not None:
            raise Failure(f"{call} cannot move time on inside a cue; put it after the line")

    def _needs_body(self, call):
        if not self.whole:
            raise Failure(f"{call} needs the whole person; cast them with Take(voice, body=True)")

    def _expression(self, name, amount, scale):
        if name not in FEELINGS:
            raise Failure(f"unknown feeling {name!r}; try {', '.join(FEELINGS)}")
        return {m: x * amount * scale.get(side(m), 1.0) for m, x in FEELINGS[name].items()}

    def beat(self, note):
        """Name this moment, such as what the character realises. It changes nothing in the picture."""
        self.beats.append((round(self.now, 4), note))
        return self._note("beat", note)

    def feel(self, name, amount=1.0, over=0.45):
        """Move into an expression over `over` seconds."""
        self.feelings.append((self.now, over, self._expression(name, amount, {})))
        stance = {c: x * min(amount, 1.5) for c, x in posture.STANCES[name].items()}
        self.stances.append((self.now, 1.4 * over if self.now else 0.0, stance))
        return self._note("feel", f"{name} {amount:g}, over {over:g} s")

    def mask(self, name, amount=1.0, over=0.45):
        """Show one feeling to hide another. What `feel` set goes on underneath, and leaks out around the eyes."""
        self.masks.append((self.now, over, self._expression(name, amount, POSED)))
        self.hiding.append((self.now, over, (1.0,)))
        front = {c: x * amount for c, x in posture.STANCES[name].items()}
        self.fronts.append((self.now, 1.4 * over if self.now else 0.0, front))
        return self._note("mask", f"{name} {amount:g}, over {over:g} s")

    def unmask(self, over=0.6):
        """Let the mask go, so that what is underneath shows."""
        self.masks.append((self.now, over, {}))
        self.hiding.append((self.now, over, (0.0,)))
        self.fronts.append((self.now, 1.4 * over, {}))
        return self._note("unmask", f"over {over:g} s")

    def react(self, name, amount=1.0):
        """Something the body does by itself. It starts now and overlaps what comes next."""
        if name not in REACTIONS:
            raise Failure(f"unknown reaction {name!r}; try {', '.join(REACTIONS)}")
        self.reactions.append((self.now, amount, name))
        return self._note("react", f"{name} {amount:g}")

    def look(self, yaw=0.0, pitch=0.0):
        """Look somewhere, in degrees: yaw to the character's left, pitch up. The head follows part of the way."""
        self.looks.append((self.now, 0.05, (yaw, pitch)))
        return self._note("look", f"{yaw:g}, {pitch:g}")

    def head(self, twist=0.0, lean=0.0, bend=0.0, over=0.6):
        """Turn the head, in degrees, on top of whatever gaze and speech do to it."""
        self.turns.append((self.now, over, (twist, lean, bend)))
        return self._note("head", f"twist {twist:g}, lean {lean:g}, bend {bend:g}, over {over:g} s")

    def camera(self, orbit=0.0, elevation=0.0, distance=70.0, on=None, cut=False):
        """Set a camera key. The camera glides from each key to the next, or with `cut` changes at once.

        `on` is what a whole person's camera looks at until it is changed: face, chest, waist, body, or a point in cm.
        """
        if on is not None:
            self._needs_body("camera(on=...)")
            self.frame = posture.pick("framing", on, self.frames) if isinstance(on, str) else tuple(on)
        now, (x, y, z) = round(self.now, 4), self.frame
        if cut and not (self.shots and now):
            raise Failure("there is nothing to cut from yet; the first shot needs no cut")
        at = [x + self.spot[0], y, z + self.spot[1]]
        for track, key in (self.shots, [orbit, elevation, distance]), (self.aims, at):
            last = track.pop() if track and track[-1][0] == now else None
            if cut:  # the shot before it lasts until the cut
                track.append([round(now - 0.001, 4), *(last or track[-1])[1:]])
            track.append([now, *key])
        what = f"orbit {orbit:g}, elevation {elevation:g}, distance {distance:g}"
        return self._note("camera", "cut to " * cut + what + (f", on {on}" if on is not None else ""))

    def _move(self, channel, value, over, late=0.0):
        """Send one channel somewhere. What is set before any time passes is how the person starts."""
        start, over = (self.now + late, over) if self.now else (0.0, 0.0)
        moves = self.channels.setdefault(channel, [(0.0, 0.0, (posture.CHANNELS[posture.plain(channel)].rest,))])
        moves.append((start, over, (value,)))

    def _occupy(self, part, side, busy, over):
        self.busy[part, side].append((self.now, over, (float(busy),)) if self.now else (0.0, 0.0, (float(busy),)))

    def arm(self, side, place, amount=1.0, over=0.7):
        """Move an arm, "L", "R" or "LR", to a place: rest, palm, offer, reach, stop, chest or open.

        Below 1, `amount` stops on the way there. The hand opens with it, unless `hand` has given it a shape.
        """
        self._needs_body("arm")
        goal = posture.pick("place", place, posture.PLACES)
        for s in posture.sides(side):
            for c, late in posture.ARM.items():
                rest = posture.CHANNELS[c].rest
                low, high = posture.CHANNELS[c].least, posture.CHANNELS[c].most
                self._move(f"{c}_{s}", min(high, max(low, rest + (goal.get(c, rest) - rest) * amount)), over, late)
            self._occupy("arm", s, place != "rest", over)
            if not self.busy["hand", s][-1][2][0]:
                self._fingers(s, posture.SHAPES[posture.COMES_WITH.get(place, "loose")], min(1.0, amount), over)
        return self._note("arm", f"{side} {place} {amount:g}, over {over:g} s")

    def _fingers(self, side, shape, amount, over):
        for c, goal, rest in zip(posture.FINGERS, shape, posture.SHAPES["loose"]):
            self._move(f"{c}_{side}", rest + (goal - rest) * amount, over)

    def hand(self, side, shape, amount=1.0, over=0.35):
        """Shape a hand, "L", "R" or "LR": loose, open, cradle, closed or point. It keeps it until it is loose again."""
        self._needs_body("hand")
        goal = posture.pick("hand", shape, posture.SHAPES)
        for s in posture.sides(side):
            self._fingers(s, goal, min(1.0, amount), over)
            self._occupy("hand", s, shape != "loose", over)
        return self._note("hand", f"{side} {shape} {amount:g}, over {over:g} s")

    def pose(self, over=0.7, **channels):
        """Set body channels by name (`sinew channels` lists them). Those it does not name stay as they are."""
        self._needs_body("pose")
        for name, value in channels.items():
            for c in posture.resolve(name, value):
                self._move(c, value, over)
                if part := posture.part(c):
                    self._occupy(part, c[-1], value != posture.CHANNELS[posture.plain(c)].rest, over)
        return self._note("pose", ", ".join(f"{c} {x:g}" for c, x in channels.items()) + f", over {over:g} s")

    def step(self, forward=0.0, left=0.0, over=None):
        """Take one step, in cm, by the way they face: a foot goes, the weight follows, and the other foot joins it."""
        self._needs_body("step")
        far = math.hypot(forward, left)
        if not far:
            raise Failure("where to? step takes forward, left or both, in cm")
        if far > 50:
            raise Failure(f"one step is at most 50 cm, not {far:g}; take more of them")
        if self.steps and self.now < (end := self.steps[-1].start + self.steps[-1].over):
            raise Failure(f"still stepping until {end:.2f} s; let time pass before the next one")
        lead = "L" if left > 0 else "R" if left < 0 else "R" if self.steps and self.steps[-1].lead == "L" else "L"
        turn = self.channels.get("turn", [(0.0, 0.0, (0.0,))])[-1][2][0]
        self.steps.append(posture.Step(self.now, over or 0.75 + 0.012 * far, left, forward, lead, turn))
        self.spot = tuple(a + b for a, b in zip(self.spot, self.steps[-1].ground()))
        return self._note("step", f"forward {forward:g}, left {left:g}, over {self.steps[-1].over:.2g} s")

    def _wait(self, seconds):
        self.pcm += bytes(2 * round(seconds * self.voice.rate))

    def hold(self, seconds):
        """Do nothing, in character."""
        self._moves_time("hold")
        self._note("hold", f"{seconds:g} s")
        self._wait(seconds)
        return self

    def listen(self, seconds):
        """Take in what someone unseen is saying: the eyes search their face and the brow answers."""
        self._moves_time("listen")
        self._note("listen", f"{seconds:g} s")
        self.listens.append((self.now, self.now + seconds))
        self._wait(seconds)
        return self

    def stare(self, seconds):
        """Do not blink for a while, starting now. The blink comes when it ends."""
        self.stares.append((self.now, self.now + seconds))
        return self._note("stare", f"{seconds:g} s")

    def say(self, line, breath=0.35, direct="", effort=1.0, **cues):
        """Speak. *Starred* words are stressed with the brow and head.

        `{name}` marks a word, and the direction passed as `name` runs as that word starts, or as the line ends:
        `t.say("No, {drop}it's fine.", drop=lambda: t.look(-12, -14).feel("sad"))`.
        `direct` tells whoever records the line how to play it, and so do sounds in brackets, such as [Sigh];
        both only reach the script. `effort` opens the mouth further for a shout, or less for a whisper.
        """
        self._moves_time("say")
        # A cue belongs to the word after it, so its space goes before it.
        marked = re.sub(r"(\s?)(\{\w+\})(\s?)", lambda m: " " * bool(m[1] or m[3]) + m[2], line).strip()
        self.script.append({"line": re.sub(r"\{\w+\}|\*", "", marked).strip(), "direct": direct})
        text, starred, marks = "", [], {}
        for i, part in enumerate(re.split(r"\*([^*]+)\*", re.sub(r"\[[^\]]*\]\s*", "", marked))):
            if "*" in part:
                raise Failure(f"unmatched * in {line!r}")
            begin = len(text)
            for piece in re.split(r"(\{\w+\})", part):
                if re.fullmatch(r"\{\w+\}", piece):
                    if piece[1:-1] not in cues:
                        raise Failure(f"{piece} in {line!r} has no direction; pass {piece[1:-1]}=lambda: ...")
                    marks[piece[1:-1]] = len(text)
                else:
                    text += piece
            if i % 2:
                starred.append((begin, len(text)))
        if extra := sorted(cues.keys() - marks.keys()):
            raise Failure(f"{extra[0]!r} is not marked in {line!r}; write {{{extra[0]}}} before a word")
        words = {name: re.compile(r"\S+").search(text, at) for name, at in marks.items()}
        spans = dict(sorted([*((m.start(), m.end()) for m in words.values() if m), *starred]))
        if breath:
            self.breaths.append((self.now, breath))
            self._wait(breath)
        self._note("say", f"{text!r}")
        start, speech = self.now, self.voice.say(text, list(spans.items()))
        if not speech.phones:
            raise Failure(f"the voice said nothing for {line!r}")
        if len(speech.stresses) != len(spans):
            raise Failure(f"the voice did not say every marked word of {line!r}")
        begins = dict(zip(spans, speech.stresses))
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
        self.stresses += [start + begins[a] for a, _ in starred]
        self.lines.append((start + speech.phones[0][0], start + quiet))
        for at, name in sorted((begins[m.start()] if m else quiet, name) for name, m in words.items()):
            self.cue = start + at
            try:
                cues[name]()
            finally:
                self.cue = None
        self.pcm += speech.pcm
        return self

    def score(self):
        """What happens when, one line a call."""
        return [f"{t:7.2f}  {call:<7} {what}" for t, call, what in sorted(self.events, key=lambda e: e[0])]

    def _talking(self, t):
        return max((bump(a - 0.12, a, b, b + 0.16, t) for a, b in self.lines), default=0.0)

    def _speech(self, t):
        """Mouth muscles for speech, and how much the character is talking, 0 to 1.

        Every sound pulls on the mouth, most at its own moment, after Cohen and Massaro (1993).
        """
        talking = self._talking(t)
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

    @staticmethod
    def _blend(track, t):
        """The expression a track of feelings has reached."""
        now = {}
        for start, over, goal in track:
            if start > t:
                break
            k = ease(start, start + over, t)
            now = {m: now.get(m, 0.0) * (1 - k) + goal.get(m, 0.0) * k for m in now | goal}
        return now

    def _feeling(self, t):
        """What shows: the feeling, less what the mask hides, and the mask."""
        now = self._blend(self.feelings, t)
        hidden = follow(self.hiding, t)[0]
        if hidden:
            now = {m: x * (1 - hidden * (1 - LEAKS.get(side(m), LEAK))) for m, x in now.items()}
        for m, x in self._blend(self.masks, t).items():
            now[m] = now.get(m, 0.0) + x
        return now

    def _reaction(self, t, talking):
        """Muscles and head angles of the reactions under way. Speech keeps the lips."""
        now = {}
        for start, amount, name in self.reactions:
            if start <= t <= start + 3:
                for m, track in REACTIONS[name].items():
                    give = 1 - talking if m in MOUTH else 1.0
                    now[m] = now.get(m, 0.0) + amount * give * along(track, t - start)
        return now

    def _attention(self):
        """While listening: where the eyes rest on the other face, and when the brow answers."""
        rng, rests, flickers, eye = random.Random(f"listen {self.seed}"), [(0.0, 0.0, (0.0, 0.0))], [], 1
        for a, b in self.listens:
            while a < b - 0.2:
                rests.append((a, 0.05, (eye * rng.uniform(1.2, 2.6), rng.uniform(-1.8, 1.0))))
                flickers.append((a + rng.uniform(0.0, 0.3), rng.uniform(0.07, 0.20)))
                a += rng.uniform(0.5, 1.1)
                eye = -eye  # from one of their eyes to the other
            rests.append((b, 0.05, (0.0, 0.0)))
        return rests, flickers

    def _blinks(self, length, rng):
        """Blink as lines end and eyes jump, and every few seconds besides."""
        jumps = [b[0] for a, b in zip(self.looks, self.looks[1:]) if math.dist(a[2], b[2]) > 9]
        out, last = [], 0.0
        for cue in sorted([end + 0.05 for _, end in self.lines] + jumps + [end for _, end in self.stares]) + [length]:
            while cue - last > 3.4:
                last += rng.uniform(2.0, 3.2)
                out.append(last)
            if cue - last > 0.9 or (not out and cue > 0.3):
                out.append(cue)
                last = cue
        staring = lambda t: any(a <= t < b for a, b in self.stares)
        return [round(t, 3) for t in out if t < length - 0.2 and not staring(t)]

    def _posture(self, count):
        """Every body channel, sampled RATE times a second."""
        rng = random.Random(f"body {self.seed}")  # its own, so that casting a body leaves the face as it was
        phase = [rng.uniform(0, math.tau) for _ in range(12)]
        skew = {"L": rng.uniform(0.6, 1.0), "R": rng.uniform(0.6, 1.0)}  # hands do not beat time alike
        names = [c for name, k in posture.CHANNELS.items() for c in posture.resolve(name, k.rest)]
        moves = {c: sorted(track, key=lambda m: m[0]) for c, track in self.channels.items()}
        chest = [(start + 0.25, 0.9, (0.10 * goal[0],)) for start, _, goal in self.looks]  # it turns a little, last
        chest[0] = (0.0, 0.0, (0.0,))
        airs = [(at, size, min((b for a, b in self.lines if a >= at), default=at + size + 1))
                for at, size in self.breaths]
        curves = {c: [] for c in names}
        for i in range(count):
            t = i / RATE
            free = {key: 1 - follow(track, t)[0] for key, track in self.busy.items()}
            now = {c: follow(moves[c], t)[0] if c in moves else posture.CHANNELS[posture.plain(c)].rest for c in names}

            def add(channel, x):
                """Add to a channel, on both sides if it names none. Arms and hands that are busy keep what they do."""
                base, part = posture.plain(channel), posture.part(channel)
                both = posture.CHANNELS[base].paired and channel == base
                for c in (f"{base}_L", f"{base}_R") if both else (channel,):
                    now[c] += x * (free[part, c[-1]] if part else 1.0)

            hidden = follow(self.hiding, t)[0]
            for track, share in ((self.stances, 1 - posture.HIDDEN * hidden), (self.fronts, posture.PUT_ON)):
                for c, x in self._blend(track, t).items():
                    add(c, share * x)
            for start, amount, name in self.reactions:
                if start <= t <= start + 3:
                    for c, track in posture.REACTIONS.get(name, {}).items():
                        add(c, amount * along(track, t - start))
            for step in self.steps:
                for c, x in step.at(t).items():
                    add(c, x)
            for at in self.stresses:  # the hands and chest beat time
                k = bump(at - 0.16, at + 0.02, at + 0.08, at + 0.50, t)
                add("spine_bend", 1.1 * k)
                for side in "LR":
                    add(f"elbow_bend_{side}", 5.0 * k * skew[side])
            wave = lambda hz, k: math.sin(math.tau * hz * t + phase[k])
            quiet = 1 - self._talking(t)
            air = quiet * (0.22 + 0.18 * wave(0.23, 0))
            for at, size, end in airs:  # in before a line, and out along it
                air = max(air, min(1.0, 0.6 + size) * ease(at, at + size, t) * (1 - ease(at + size, end, t)))
            add("breath", air)
            add("weight", 0.05 * wave(0.07, 1) + 0.03 * wave(0.19, 2))
            add("spine_twist", follow(chest, t)[0] + 0.5 * wave(0.09, 3))
            add("spine_lean", 0.4 * wave(0.12, 4))
            for side, k in (("L", 5), ("R", 8)):  # not through `add`: an arm held out drifts too
                now[f"elbow_bend_{side}"] += 0.8 * wave(0.17, k) + 0.4 * wave(0.41, k + 1)
                now[f"arm_forward_{side}"] += 0.5 * wave(0.14, k + 2) + 0.35 * wave(0.37, k)
            for c, x in now.items():
                k = posture.CHANNELS[posture.plain(c)]
                curves[c].append(min(k.most, max(k.least, x)))
        return curves

    def _curves(self, count, length, rng):
        """Every muscle and angle, sampled RATE times a second."""
        phase = [rng.uniform(0, math.tau) for _ in range(6)]
        darts, t = [(0.0, 0.0, (0.0, 0.0))], 0.4
        while t < length:  # eyes are never quite still
            darts.append((t, 0.05, (rng.uniform(-1.3, 1.3), rng.uniform(-0.8, 0.8))))
            t += rng.uniform(0.35, 1.1)
        trailing = [(start + 0.10, 0.55, goal) for start, _, goal in self.looks]
        trailing[0] = self.looks[0]
        rests, flickers = self._attention()
        muscles, angles = {}, {k: [] for k in ("twist", "lean", "bend", "yaw", "pitch")}
        for i in range(count):
            t = i / RATE
            speech, talking = self._speech(t)
            face = self._feeling(t)
            for m in face:  # speech owns the lips while it lasts
                base = side(m)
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
            for at, size in flickers:
                k = bump(at, at + 0.18, at + 0.30, at + 0.75, t)
                add.append({"frontalis_medial": size * k, "frontalis_lateral": 0.5 * size * k} if k else {})
            reaction = self._reaction(t, talking)
            add.append({m: x for m, x in reaction.items() if m not in ANGLES})
            for layer in add:
                for m, x in layer.items():
                    face[m] = face.get(m, 0.0) + x
            for m, x in face.items():
                muscles.setdefault(m, [0.0] * count)[i] = min(1.0, max(0.0, x))

            yaw, pitch = follow(self.looks, t)
            dart = follow(darts, t)
            late = [0.35 * x for x in follow(trailing, t)]
            rest = follow(rests, t)
            turn = zip(("twist", "lean", "bend"), follow(self.turns, t))
            twist, lean, bend = (x + reaction.get(k, 0.0) for k, x in turn)
            sway = lambda hz, k: math.sin(math.tau * hz * t + phase[k]) * (1 + 0.9 * talking)
            angles["twist"].append(twist + late[0] + 0.9 * sway(0.13, 0) + 0.5 * sway(0.31, 1))
            angles["lean"].append(lean + 0.7 * sway(0.11, 2) + 0.4 * sway(0.27, 3))
            angles["bend"].append(bend - late[1] + nod + 0.5 * sway(0.17, 4) + 0.35 * sway(0.43, 5))
            angles["yaw"].append(yaw - late[0] + dart[0] + rest[0])
            angles["pitch"].append(pitch - late[1] + dart[1] + rest[1])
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
        halves = {}
        for m, curve in sorted(muscles.items()):
            if m in MIDLINE or m in MOUTH or m.endswith(("_L", "_R")):
                gains = {m: 1.0}
            else:
                skew = rng.uniform(-0.10, 0.10)  # no face is symmetrical
                gains = {f"{m}_L": 1 + skew, f"{m}_R": 1 - skew}
            for half, gain in gains.items():
                old = halves.get(half, [0.0] * count)
                halves[half] = [max(o, min(1.0, x * gain)) for o, x in zip(old, curve)]
        whole = {}
        if self.whole:
            body = self._posture(count)
            # The neck undoes what the trunk does, so that looking at 0, 0 is always looking at the other person.
            # Standing on one leg leans the trunk too: `Rig::pose` in crates/core/src/body.rs.
            sway = [-1.5 * w for w in body["weight"]]
            for angle, trunk in (("twist", ("pelvis_twist", "spine_twist")), ("bend", ("pelvis_bend", "spine_bend")),
                                 ("lean", ("pelvis_lean", "spine_lean"))):
                undo = zip(angles[angle], body[trunk[0]], body[trunk[1]], sway if angle == "lean" else [0.0] * count)
                angles[angle] = [x - a - b - c for x, a, b, c in undo]
            whole["body"] = {}
            for c, curve in body.items():
                k = posture.CHANNELS[posture.plain(c)]
                if max(abs(x - k.rest) for x in curve) > posture.TOLERANCE[k.unit]:
                    whole["body"][c] = reduce(curve, posture.TOLERANCE[k.unit])
            if not self.shots:
                whole["camera"], self.aims = [[0.0, 0.0, 4.0, 400.0]], [[0.0, *self.frames["body"]]]
            whole["aim"] = self.aims
            if self.build:
                whole["build"] = self.build
            if self.holds:
                whole["holds"] = self.holds
        return {
            "version": 1, "fps": self.fps, "duration": length, "identity": self.identity, "hair": self.hair,
            "blinks": self._blinks(length, rng),
            "muscles": {m: reduce(drive(c), 0.006) for m, c in sorted(halves.items()) if max(c) >= 0.01},
            "head": {k: reduce(angles[k], 0.05) for k in ("twist", "lean", "bend")},
            "gaze": {k: reduce(angles[k], 0.10) for k in ("yaw", "pitch")},
            "camera": self.shots or [[0.0, 0.0, 0.0, 70.0]], **whole,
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


def play(path, voice):
    """Run a take file with a voice."""
    if not path.is_file():
        raise Failure(f"{path} does not exist")
    direct = runpy.run_path(str(path)).get("take")
    if not callable(direct):
        raise Failure(f"{path} has no function take(voice)")
    take = direct(voice)
    if not isinstance(take, Take):
        raise Failure(f"take(voice) in {path} must return its Take")
    return take


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("take", type=pathlib.Path)
    p.add_argument("-o", "--out", type=pathlib.Path, default=pathlib.Path("out"), help="folder to write to")
    p.add_argument("--voice", default="kokoro", help="kokoro, kokoro:af_heart, espeak or recorded:FOLDER")
    p.add_argument("--script", action="store_true", help="only print the lines and their direction, as JSON")
    p.add_argument("--score", action="store_true", help="only print what happens when, in this voice's timing")
    a = p.parse_args()
    take = play(a.take, voices.Espeak() if a.script else voices.load(a.voice))
    if a.score:
        print("\n".join([*take.score(), f"{take.now:7.2f}  end"]))
        return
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
