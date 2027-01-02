#!/usr/bin/env python3
"""Fit a build to people who were measured (ADR-012): prints an entry for `BUILDS` in tools/posture.py.

Usage: fit_build.py MHR_ASSET_DIR ANSUR_CSV

ANSUR_CSV is the survey's public file of men (Gordon et al. 2012, public domain). `task fit-build` fetches both it and MHR.
This measures MHR's body where the survey's tape and calipers went, and solves for bone lengths and identity weights
together: least squares toward the mean of the chosen people, with a pull toward MHR's average person.

Units are centimetres, arms hang, +Y is up. Needs PyTorch and the `mhr` package.
"""
import csv, pathlib, statistics, sys
import numpy as np
import torch
from mhr import MHR

from convert import BUILD

FLESH = 20  # the identity weights that shape the body; the rest are for the face and hands
# How far a part usually strays from the average person's, in cm: the less, the more firmly the fit holds on to it.
STRAY = {"shoulders": 3.0, "hips": 0.6, "torso": 3.0, "neck": 0.6, "upper_arms": 1.5, "forearms": 1.5, "thighs": 3.0,
         "shins": 3.0, "hands": 0.9}
# What to match, and how closely in cm.
CLOSE = {"stature": 0.3, "biacromialbreadth": 0.4, "bideltoidbreadth": 0.6, "chestcircumference": 1.0, "chestdepth": 0.6,
         "waistcircumference": 1.5, "waistbreadth": 0.8, "waistdepth": 0.6, "buttockcircumference": 1.5,
         "buttockdepth": 0.8, "hipbreadth": 0.8, "neckcircumference": 0.6, "bicepscircumferenceflexed": 1.5,
         "forearmcircumferenceflexed": 1.0, "wristcircumference": 0.4, "thighcircumference": 1.5,
         "lowerthighcircumference": 1.2, "calfcircumference": 1.0, "anklecircumference": 0.8, "crotchheight": 0.8,
         "kneeheightmidpatella": 0.8, "shoulderelbowlength": 0.5, "radialestylionlength": 0.5, "handlength": 0.3,
         # The survey has nothing between chest and waist. On someone fit, the front runs straight between them.
         "bulge1": 0.25, "bulge2": 0.25, "bulge3": 0.25, "bulge4": 0.25}
HEIGHTS = ("chestheight", "waistheightomphalion", "buttockheight")


def fit_man(r):
    """Aged 25 to 35, of a healthy weight, not short, and clearly narrower at the waist than the chest."""
    bmi = r["weightkg"] / (r["stature"] / 100) ** 2
    return 25 <= r["age"] <= 35 and 22 <= bmi <= 26 and r["stature"] >= 174 \
        and r["chestcircumference"] - r["waistcircumference"] >= 17


def survey(path, wanted):
    """The mean of everyone who is wanted, in cm."""
    with open(path, encoding="latin-1") as f:
        rows = [{k.lower(): v for k, v in r.items()} for r in csv.DictReader(f)]
    keep = [c for c in CLOSE if not c.startswith("bulge")] + list(HEIGHTS) + ["weightkg"]
    people = [{c: float(r[c]) / 10 for c in keep} | {"age": int(r["age"])} for r in rows]  # mm, and tenths of a kg
    people = [p for p in people if wanted(p)]
    print(f"{len(people)} of {len(rows)} people", file=sys.stderr)
    return {c: statistics.fmean(p[c] for p in people) for c in keep}


def girth(points):
    """Length of a tape around points in a plane: the perimeter of their convex hull."""
    points = points[np.lexsort(points.T[::-1])]

    def half(points):
        hull = []
        for p in points:
            while len(hull) > 1 and np.linalg.det([hull[-1] - hull[-2], p - hull[-2]]) <= 0:
                hull.pop()
            hull.append(p)
        return hull[:-1]

    hull = np.array(half(points) + half(points[::-1]))
    return np.linalg.norm(hull - np.roll(hull, 1, 0), axis=1).sum()


class Body:
    """MHR with its arms hanging, and the survey's measures of it."""

    def __init__(self, assets, heights):
        rig, lod = np.load(assets / "rig.npz"), np.load(assets / "lod1.npz")
        self.model = MHR.from_files(folder=assets, device="cpu", lod=1)
        self.joints, self.params = [list(map(str, rig[k])) for k in ("joint_names", "parameter_names")]
        self.faces, self.heights = lod["faces"].astype(int), heights
        weights = np.zeros((len(lod["base_shape"]), len(self.joints)))
        np.add.at(weights, (np.arange(len(weights))[:, None], lod["skin_indices"]), lod["skin_weights"])

        def on(*parts):
            return weights[:, [i for i, n in enumerate(self.joints) if n.startswith(parts)]].sum(1)

        palm, fingers = ("wrist", "thumb"), ("index", "middle", "ring", "pinky")
        arm = {s: on(*(f"{s}_{p}" for p in ("uparm", "lowarm", *palm, *fingers))) for s in "lr"}
        leg = on(*(f"l_{p}" for p in ("upleg", "lowleg", "foot", "subtalar", "talocrural", "transversetarsal", "ball")))
        self.trunk = self.faces[((arm["l"] + arm["r"])[self.faces] < 0.5).all(1)]
        self.arm, self.leg = (self.faces[(w[self.faces] > 0.5).all(1)] for w in (arm["l"], leg))
        self.hand = on(*(f"l_{p}" for p in (*palm, *fingers))) - on("l_wrist_twist") > 0.9
        base = lod["base_shape"]
        middle = np.nonzero((np.abs(base[:, 0]) < 0.6) & (base[:, 1] > 60) & (base[:, 1] < 100))[0]
        self.crotch = middle[base[middle, 1].argmin()]
        self.hang = {}
        self.hang = self._hang(np.array([0.10, -0.995, 0.0]))

    def _hang(self, want):
        """Shoulder angles that make the upper arms point this way."""
        def off(angles):
            self.hang = {f"{s}_uparm_{k}": v for s in "lr" for k, v in zip(("ry", "rz"), angles)}
            _, skeleton = self.pose(np.zeros((1, FLESH + len(BUILD))))
            bone = self.joint(skeleton[0], "l_lowarm") - self.joint(skeleton[0], "l_uparm")
            return (bone / np.linalg.norm(bone) - want)[[0, 2]]

        angles, h = np.zeros(2), 0.01
        for _ in range(6):
            now = off(angles)
            angles = angles - np.linalg.solve(np.stack([(off(angles + d) - now) / h for d in h * np.eye(2)], 1), now)
        off(angles)
        return self.hang

    def joint(self, skeleton, name):
        return skeleton[self.joints.index(name), :3]

    def pose(self, x):
        """Vertices and skeletons of people given as rows of identity weights, then of cm in the order of BUILD."""
        identity, pose = torch.zeros(len(x), 45), torch.zeros(len(x), 204)
        identity[:, :FLESH] = torch.tensor(x[:, :FLESH])
        for name, v in self.hang.items():
            pose[:, self.params.index(name)] = float(v)
        for (part, (names, cm)), v in zip(BUILD.items(), x[:, FLESH:].T):
            for name in names:
                pose[:, self.params.index(name)] = torch.tensor(np.log2(1 + v / cm) if part == "hands" else v / cm)
        with torch.no_grad():
            vertices, skeletons = self.model(identity, pose, torch.zeros(len(x), 72))
        return vertices.numpy().astype(float), skeletons.numpy().astype(float)

    def measure(self, v, skeleton):
        floor = v[:, 1].min()
        stature = v[:, 1].max() - floor
        joint = lambda name: self.joint(skeleton, name)
        level = {n: floor + y * stature / self.heights["stature"] for n, y in self.heights.items()}

        def cut(faces, at, normal=(0, 1, 0)):
            """Points where a plane crosses a surface."""
            d = (v - at) @ normal
            f = faces[(d[faces] > 0).any(1) & (d[faces] <= 0).any(1)]
            ends = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
            a, b = ends[(d[ends[:, 0]] > 0) != (d[ends[:, 1]] > 0)].T
            t = (d[a] / (d[a] - d[b]))[:, None]
            return v[a] * (1 - t) + v[b] * t

        def tape(faces, at, normal=(0, 1, 0)):
            n = np.array(normal, float) / np.linalg.norm(normal)
            u = np.cross(n, [0, 0, 1] if abs(n[2]) < 0.9 else [1, 0, 0])
            u /= np.linalg.norm(u)
            return girth((cut(faces, at, n) - at) @ np.c_[u, np.cross(n, u)])

        def along(a, b, t):
            return a + (b - a) * t

        up = lambda y: np.array([0, y, 0.0])
        shoulder, elbow, wrist = joint("l_uparm"), joint("l_lowarm"), joint("l_wrist")
        hip, knee, ankle, neck, head = (joint(n) for n in ("l_upleg", "l_lowleg", "l_foot", "c_neck", "c_head"))
        m = {"stature": stature, "biacromialbreadth": 2 * shoulder[0],
             "bideltoidbreadth": max(np.ptp(cut(self.faces, up(y))[:, 0]) for y in shoulder[1] - np.linspace(10, 2, 6)),
             "neckcircumference": min(tape(self.trunk, along(neck, head, t), head - neck) for t in (0.45, 0.6, 0.75)),
             "bicepscircumferenceflexed": tape(self.arm, along(shoulder, elbow, 0.6), elbow - shoulder),
             "forearmcircumferenceflexed":
                 max(tape(self.arm, along(elbow, wrist, t), wrist - elbow) for t in (0.15, 0.22, 0.3)),
             "wristcircumference": min(tape(self.arm, along(elbow, wrist, t), wrist - elbow) for t in (0.9, 0.95, 1)),
             "thighcircumference": tape(self.leg, along(hip, knee, 0.28)),
             "lowerthighcircumference": tape(self.leg, along(hip, knee, 0.87)),
             "calfcircumference": max(tape(self.leg, along(knee, ankle, t)) for t in (0.25, 0.32, 0.4)),
             "anklecircumference": min(tape(self.leg, along(knee, ankle, t)) for t in (0.85, 0.92)),
             "crotchheight": v[self.crotch, 1] - floor, "kneeheightmidpatella": knee[1] - floor,
             "shoulderelbowlength": np.linalg.norm(elbow - shoulder),
             "radialestylionlength": np.linalg.norm(wrist - elbow),
             "handlength": np.linalg.norm(v[self.hand] - wrist, axis=1).max()}
        for name, y in zip(("chest", "waist", "buttock"), (level[h] for h in HEIGHTS)):
            m[f"{name}circumference"] = tape(self.trunk, up(y))
            m[f"{name}breadth"], _, m[f"{name}depth"] = np.ptp(cut(self.trunk, up(y)), axis=0)
        seat = level["buttockheight"]
        m["hipbreadth"] = max(np.ptp(cut(self.trunk, up(y))[:, 0]) for y in np.linspace(seat - 6, seat + 4, 5))

        def front(y):
            p = cut(self.trunk, up(y))
            return np.array([p[np.abs(np.abs(p[:, 0]) - x) < 1.5][:, 2].max() for x in (0, 8)])

        chest, waist = level["chestheight"], level["waistheightomphalion"]
        for i, t in enumerate((0.2, 0.4, 0.6, 0.8)):
            m[f"bulge{i + 1}"] = (front(along(chest, waist, t)) - along(front(chest), front(waist), t)).mean()
        return m


def solve(body, goal):
    """Gauss-Newton in units of how far each number usually strays. Measures on a mesh are not quite smooth, so each
    round keeps the best of several step lengths, and the fit ends when none of them is an improvement."""
    stray = np.r_[np.ones(FLESH), [STRAY[p] for p in BUILD]]
    near = 1 / np.array(list(CLOSE.values()))
    row = lambda m: np.array([m[c] for c in CLOSE])
    measured = lambda x: [row(body.measure(*p)) for p in zip(*body.pose(x * stray))]
    x, h = np.zeros(len(stray)), 0.15
    now, least = measured(x[None])[0], np.inf
    while True:
        slope = np.stack([(m - now) / h for m in measured(x + h * np.eye(len(x)))], 1)
        a, b = np.r_[slope * near[:, None], np.eye(len(x))], np.r_[(row(goal) - now) * near, -x]
        step = np.linalg.lstsq(a, b, rcond=None)[0]
        tries = np.array([x + share * step for share in (1, 0.7, 0.5, 0.3, 0.15, 0.07)])
        tries[:, :FLESH] = tries[:, :FLESH].clip(-3, 3)
        got = measured(tries)
        misses = [(((row(goal) - m) * near) ** 2).sum() + (t ** 2).sum() for m, t in zip(got, tries)]
        best = int(np.argmin(misses))
        if misses[best] > least - 0.01:
            return x * stray
        x, now, least = tries[best], got[best], misses[best]
        print(f"miss {least:.2f}", file=sys.stderr)


def main():
    assets, path = map(pathlib.Path, sys.argv[1:])
    people = survey(path, fit_man)
    body = Body(assets, {c: people[c] for c in ("stature", *HEIGHTS)})
    average = body.measure(*(p[0] for p in body.pose(np.zeros((1, FLESH + len(BUILD))))))
    goal = people | {f"bulge{i}": 0.0 for i in range(1, 5)}
    # Where the survey measured bone under skin from landmarks MHR lacks, or a flexed arm, allow for the difference.
    goal["biacromialbreadth"] -= 3.9  # from the tips of the shoulder blades to the joints
    goal["shoulderelbowlength"] -= 9.7  # from the shoulder's tip to below the bent elbow, and not joint to joint
    goal["bicepscircumferenceflexed"] -= 3.0
    goal["forearmcircumferenceflexed"] -= 1.0
    x = solve(body, goal)
    got = body.measure(*(p[0] for p in body.pose(x[None])))
    print(f"{'cm':28}{'average':>9}{'fitted':>9}{'goal':>9}", file=sys.stderr)
    for c in CLOSE:
        print(f"{c:28}{average[c]:9.1f}{got[c]:9.1f}{goal[c]:9.1f}", file=sys.stderr)
    print({"build": {p: round(float(v), 1) for p, v in zip(BUILD, x[FLESH:])},
           "identity": [round(float(v), 2) for v in x[:FLESH]]})


if __name__ == "__main__":
    main()
