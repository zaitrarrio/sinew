"""What a take can tell the body to do: channels, arm places, hand shapes, stances and steps (ADR-011); and the people it
can cast (ADR-012).

All but those people is set by eye, in the channels that `sinew channels` lists. Limbs are written once, for either side.
"""
import difflib, math
from typing import NamedTuple


class Channel(NamedTuple):
    rest: float
    least: float
    most: float
    unit: str = "deg"
    paired: bool = True


# As in crates/core/src/body.rs; a test holds the two together.
CHANNELS = {
    **{name: Channel(*c, paired=False) for name, c in {
        "move_left": (0, -500, 500, "cm"), "move_forward": (0, -500, 500, "cm"), "turn": (0, -360, 360),
        "weight": (0, -1, 1, "-1..1"), "breath": (0, 0, 1, "0..1"),
        "pelvis_left": (0, -14, 14, "cm"), "pelvis_up": (0, -60, 3, "cm"), "pelvis_forward": (0, -20, 14, "cm"),
        "pelvis_twist": (0, -35, 35), "pelvis_lean": (0, -15, 15), "pelvis_bend": (0, -20, 60),
        "spine_twist": (0, -50, 50), "spine_lean": (0, -35, 35), "spine_bend": (0, -25, 70)}.items()},
    "shoulder_up": Channel(0, -6, 29), "shoulder_forward": Channel(0, -17, 17), "arm_out": Channel(13, -25, 150),
    "arm_forward": Channel(2, -50, 170), "arm_turn_in": Channel(22, -60, 80), "elbow_bend": Channel(16, 4, 145),
    "forearm_turn_in": Channel(8, -95, 80), "wrist_bend": Channel(6, -70, 80), "wrist_side": Channel(0, -35, 25),
    "index_curl": Channel(0.22, 0, 1, "0..1"), "fingers_curl": Channel(0.30, 0, 1, "0..1"),
    "thumb_curl": Channel(0.25, 0, 1, "0..1"), "fingers_spread": Channel(0.10, 0, 1, "0..1"),
    "foot_out": Channel(0, -8, 40, "cm"), "foot_forward": Channel(0, -60, 60, "cm"), "foot_up": Channel(0, 0, 60, "cm"),
    "foot_turn_out": Channel(0, -25, 60), "heel_up": Channel(0, 0, 40), "leg_free": Channel(0, 0, 1, "0..1"),
    "hip_forward": Channel(0, -30, 120), "hip_out": Channel(2, -25, 60), "hip_turn_out": Channel(6, -35, 45),
    "knee_bend": Channel(8, 0, 150), "ankle_bend": Channel(0, -50, 30),
}
# How closely keys follow a curve, by unit.
TOLERANCE = {"deg": 0.10, "cm": 0.03, "0..1": 0.004, "-1..1": 0.004}
# The joints of an arm, and how long after the shoulder each sets off.
ARM = {"arm_out": 0.0, "arm_forward": 0.0, "arm_turn_in": 0.02, "elbow_bend": 0.04, "forearm_turn_in": 0.07,
       "wrist_bend": 0.10, "wrist_side": 0.10}
FINGERS = ("index_curl", "fingers_curl", "thumb_curl", "fingers_spread")

# Hand shapes, in the order of FINGERS.
SHAPES = {
    "loose": tuple(CHANNELS[c].rest for c in FINGERS),
    "open": (0.05, 0.09, 0.05, 0.20),
    "cradle": (0.20, 0.30, 0.12, 0.08),  # around something that lies in the palm
    "closed": (0.97, 1.00, 0.95, 0.00),
    "point": (0.02, 0.90, 0.70, 0.00),
}
# Where an arm can be, for a right arm or a left one. Solved from where the hand should be and which way it faces.
PLACES = {
    "rest": {},
    # Before the belly, palm up: to look at what is in it.
    "palm": {"arm_out": 10, "arm_forward": 10, "arm_turn_in": 24, "elbow_bend": 72, "forearm_turn_in": -80,
             "wrist_bend": 20},
    # Held out to the other person, palm up and tipped toward them.
    "offer": {"arm_out": 0, "arm_forward": 35, "arm_turn_in": 19, "elbow_bend": 47, "forearm_turn_in": -95,
              "wrist_bend": -9, "wrist_side": 1},
    # Toward them, palm in, as if to take their arm.
    "reach": {"arm_out": -6, "arm_forward": 41, "arm_turn_in": -8, "elbow_bend": 50, "forearm_turn_in": 62,
              "wrist_bend": 1},
    # Palm to them, fingers up.
    "stop": {"arm_out": 4, "arm_forward": 30, "arm_turn_in": -1, "elbow_bend": 74, "forearm_turn_in": 80,
             "wrist_bend": -55, "wrist_side": 4},
    # Flat on the chest.
    "chest": {"arm_out": 23, "arm_forward": 27, "arm_turn_in": 53, "elbow_bend": 108, "forearm_turn_in": -34,
              "wrist_bend": 23, "wrist_side": 7},
    # Low and away from the side, palm up: nothing to hide, nothing to be done.
    "open": {"arm_out": 3, "arm_forward": 9, "arm_turn_in": -39, "elbow_bend": 48, "forearm_turn_in": -50,
             "wrist_bend": 18, "wrist_side": 3},
}
# The hand that comes with a place, unless the take has already given the hand something to do.
COMES_WITH = {"palm": "cradle", "offer": "open", "reach": "open", "stop": "open", "chest": "open", "open": "open"}

# What a feeling does to the way a person stands, added to the pose.
STANCES = {
    "neutral": {},
    "warm": {"spine_bend": 1.5, "shoulder_up": -1},
    "joy": {"spine_bend": -3, "shoulder_forward": -4, "shoulder_up": 1.5},
    "wry": {"weight": 0.30, "spine_lean": -2.5, "shoulder_up": -1},
    "sad": {"spine_bend": 5.5, "shoulder_forward": 6, "shoulder_up": -3, "pelvis_forward": 1.0},
    "anger": {"spine_bend": 3.5, "shoulder_up": 4, "arm_out": 3, "elbow_bend": 8, "index_curl": 0.40,
              "fingers_curl": 0.45, "thumb_curl": 0.35},
    "fear": {"spine_bend": -3.5, "shoulder_up": 7, "shoulder_forward": 4, "elbow_bend": 12, "pelvis_forward": -2.0},
    "surprise": {"spine_bend": -4, "shoulder_up": 4, "elbow_bend": 8, "fingers_spread": 0.15},
    "disgust": {"spine_bend": -4, "spine_twist": 5, "shoulder_up": 3, "pelvis_forward": -1.0},
    "thinking": {"weight": 0.25, "spine_lean": 1.5, "spine_bend": 1},
}
# People watch their faces, not their shoulders: how much of a stance a mask hides, and how much of its own it adds.
HIDDEN, PUT_ON = 0.2, 0.2

# What reactions do below the neck: channel -> (seconds, value to add) keys.
REACTIONS = {
    "flinch": {"shoulder_up": [(0, 0), (0.13, 8), (0.50, 3.5), (1.40, 0)],
               "spine_bend": [(0, 0), (0.15, -3.5), (0.60, -1.5), (1.50, 0)],
               "elbow_bend": [(0, 0), (0.16, 9), (0.60, 4), (1.40, 0)],
               "breath": [(0, 0), (0.15, 0.6), (0.80, 0.4), (1.60, 0)]},
    "almost_speak": {"breath": [(0, 0), (0.30, 0.7), (0.70, 0.6), (1.60, 0)],
                     "spine_bend": [(0, 0), (0.35, 1.5), (0.80, 1.0), (1.60, 0)],
                     "elbow_bend": [(0, 0), (0.40, 12), (0.75, 11), (1.60, 0)],
                     "index_curl": [(0, 0), (0.40, -0.10), (0.80, -0.06), (1.60, 0)]},
    "tremble": {"shoulder_up": [(0, 0), *((0.12 + i * 0.09, 1.6 if i % 2 else 0.4) for i in range(18)), (1.9, 0)],
                "breath": [(0, 0), *((0.15 + i * 0.27, 0.30 if i % 2 else 0.05) for i in range(6)), (1.9, 0)]},
    "gasp": {"breath": [(0, 0), (0.25, 0.9), (0.80, 0.7), (1.80, 0)],
             "shoulder_up": [(0, 0), (0.20, 6), (0.80, 3), (1.60, 0)],
             "spine_bend": [(0, 0), (0.20, -2.5), (0.90, -1), (1.70, 0)]},
    "scoff": {"shoulder_up": [(0, 0), (0.12, 3.5), (0.55, 0)],
              "spine_bend": [(0, 0), (0.14, -2), (0.60, 0.5), (1.10, 0)]},
    "clench": {"index_curl": [(0, 0), (0.18, 0.75), (0.80, 0.70), (1.30, 0)],
               "fingers_curl": [(0, 0), (0.18, 0.70), (0.80, 0.65), (1.30, 0)],
               "thumb_curl": [(0, 0), (0.20, 0.70), (0.80, 0.65), (1.30, 0)],
               "elbow_bend": [(0, 0), (0.20, 5), (0.80, 4), (1.30, 0)]},
    "close_eyes": {"breath": [(0, 0), (0.60, 0.5), (1.20, 0.4), (2.20, 0)]},
    "shrug": {"shoulder_up": [(0, 0), (0.28, 17), (0.75, 15), (1.30, 0)],
              "spine_bend": [(0, 0), (0.30, -2), (0.80, -1.5), (1.40, 0)],
              "arm_out": [(0, 0), (0.32, 7), (0.80, 6), (1.50, 0)],
              "elbow_bend": [(0.02, 0), (0.36, 44), (0.82, 41), (1.55, 0)],
              "forearm_turn_in": [(0.04, 0), (0.38, -62), (0.84, -58), (1.55, 0)],
              "fingers_curl": [(0.05, 0), (0.40, -0.18), (0.85, -0.15), (1.50, 0)],
              "index_curl": [(0.05, 0), (0.40, -0.16), (0.85, -0.13), (1.50, 0)]},
    "sigh": {"breath": [(0, 0), (0.75, 1.0), (1.00, 0.95), (2.30, 0)],
             "shoulder_up": [(0, 0), (0.75, 4.5), (1.00, 4), (2.10, -3), (2.95, 0)],
             "spine_bend": [(0, 0), (0.75, -2.5), (1.00, -2), (2.10, 3.5), (2.95, 0)]},
}

# Where a camera can look: points in cm, x toward the person's left and y up from the floor.
# These are for the average person, and `frames` moves them for others.
FRAMES = {"face": (0.0, 159.6, 3.5), "chest": (0.0, 144.0, 6.0), "waist": (0.0, 130.0, 10.0), "body": (0.0, 90.0, 0.0)}
# People a take can cast, as what sets them apart from the average person: bone lengths in cm, and flesh (ADR-012).
BUILDS = {
    # A fit man of 25 to 35, 180 cm tall. Solved by tools/fit_build.py from 59 men of the ANSUR II survey.
    "man": {
        "build": {"shoulders": 3.5, "hips": -0.9, "torso": 2.6, "neck": 0.1, "upper_arms": 1.8, "forearms": 0.6,
                  "thighs": 3.0, "shins": 1.9, "hands": 1.8},
        "identity": [-0.64, -1.78, -0.99, -1.71, -1.23, 1.52, 0.19, 2.76, -0.72, 0.58,
                     -0.47, -0.68, 0.37, -0.69, 0.81, 0.25, -0.15, -0.34, 1.16, -0.34],
    },
}
THINGS = ("key",)  # as in crates/core/src/prop.rs


class Failure(Exception):
    """A direction that cannot be followed, with the reason."""


def plain(name):
    """A channel's name without its side."""
    return name.removesuffix("_L").removesuffix("_R")


def part(name):
    """Which busy thing a channel belongs to, "arm" or "hand", if it does."""
    return "arm" if plain(name) in ARM else "hand" if plain(name) in FINGERS else None


def frames(build):
    """The named framings for a person with these bones, who is taller or shorter below each of them."""
    legs, torso, neck = build.get("thighs", 0) + build.get("shins", 0), build.get("torso", 0), build.get("neck", 0)
    up = {"face": legs + torso + neck, "chest": legs + 0.8 * torso, "waist": legs + 0.5 * torso,
          "body": 0.5 * (legs + torso + neck)}
    return {name: (x, round(y + up[name], 4), z) for name, (x, y, z) in FRAMES.items()}


def sides(side):
    if side not in ("L", "R", "LR"):
        raise Failure(f"{side!r}; a side is L, R or LR")
    return side


def pick(kind, name, table):
    if name not in table:
        raise Failure(f"unknown {kind} {name!r}; try {', '.join(table)}")
    return table[name]


def resolve(name, value):
    """The channels that a name stands for, after checking that they exist and take the value."""
    c = CHANNELS.get(plain(name))
    if c is None:
        near = difflib.get_close_matches(name, CHANNELS, 3, 0.4)
        hint = f"did you mean {', '.join(near)}?" if near else "see `sinew channels`"
        raise Failure(f"no channel {name!r}; {hint}")
    if not c.paired and name != plain(name):
        raise Failure(f"{plain(name)} has no sides; drop the {name[-2:]}")
    if not c.least <= value <= c.most:
        raise Failure(f"{name} takes {c.least:g} to {c.most:g}, not {value:g}")
    return [name] if not c.paired or name != plain(name) else [f"{name}_L", f"{name}_R"]


def ease(a, b, t):
    """0 before a, 1 after b, smooth between: the curve Sinew draws between keys."""
    u = min(1.0, max(0.0, (t - a) / (b - a))) if b > a else float(t >= b)
    return u * u * (3 - 2 * u)


class Step(NamedTuple):
    """One step: the leading foot goes, the weight follows it, and the other foot joins."""
    start: float
    over: float
    left: float
    forward: float
    lead: str
    turn: float  # which way the person faces, in degrees

    def ground(self):
        """How far it takes them across the floor: left and forward of where they first stood."""
        c, s = math.cos(math.radians(self.turn)), math.sin(math.radians(self.turn))
        return c * self.left + s * self.forward, c * self.forward - s * self.left

    def at(self, t):
        """What it adds to each channel at a time. Afterwards only the person's place has changed."""
        s = (t - self.start) / self.over
        if s <= 0:
            return {}
        if s >= 1:
            return dict(zip(("move_left", "move_forward"), self.ground()))
        far, trunk = math.hypot(self.left, self.forward), ease(0, 1, s)
        out = {c: x * trunk for c, x in zip(("move_left", "move_forward"), self.ground())}
        other = "R" if self.lead == "L" else "L"
        for foot, a, b in ((self.lead, 0.06, 0.48), (other, 0.52, 0.94)):
            # Off the floor before it travels, and down again once it has arrived.
            u, gone = min(1.0, max(0.0, (s - a) / (b - a))), ease(a + 0.04, b - 0.04, s)
            out[f"foot_up_{foot}"] = (2.2 + 0.07 * far) * math.sin(math.pi * u)
            out[f"foot_forward_{foot}"] = self.forward * (gone - trunk)
            out[f"foot_out_{foot}"] = self.left * (gone - trunk) * (1 if foot == "L" else -1)
            if self.forward > 0:  # push off with the toes
                out[f"heel_up_{foot}"] = 0.5 * far * ease(a - 0.08, a + 0.12, s) * (1 - ease(a + 0.16, b - 0.06, s))
        onto = 1 if self.lead == "L" else -1
        first = ease(0, 0.14, s) * (1 - ease(0.38, 0.56, s))
        then = ease(0.38, 0.56, s) * (1 - ease(0.82, 1, s))
        out["weight"] = 0.55 * onto * (then - first)
        swing = 0.25 * self.forward * (then + first)
        out[f"arm_forward_{other}"], out[f"arm_forward_{self.lead}"] = swing, -swing
        return out
