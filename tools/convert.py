#!/usr/bin/env python3
"""Convert Meta's MHR v1 assets into Sinew's compact assets: the head, or the whole dressed body.

Usage: convert.py MHR_ASSET_DIR OUT.sinew [--body] [--fixture FIXTURE.sinew]

Crops LOD1 to head and shoulders, removes the flat caps over the eye and mouth
openings, and adds eyeballs, teeth, tongue and a mouth cavity that ride on the same
rig. With --body it keeps the whole figure, puts clothes on it (dress.py) and leaves out
the skin they cover. With --fixture (needs PyTorch and the `mhr` package) it also writes
reference vertices from Meta's own model for the parity test.

Units are centimetres. +Y is up, +Z is the direction the face looks, +X is its left.
"""
import argparse, ctypes, json, pathlib, subprocess, tempfile
from collections import defaultdict
import numpy as np

import dress

POSE = ["neck_twist", "neck_lean", "neck_bend", "head_twist", "head_lean", "head_bend"]
FINGERS = ["index", "middle", "ring", "pinky"]
LIMBS = ["clavicle_ry", "clavicle_rz", "uparm_twist", "uparm_ry", "uparm_rz", "elbow_bend", "lowarm_twist",
         "wrist_ry", "wrist_rz", "thumb0_ry", "thumb0_rz", "thumb1_rz", "thumb2_rz", "thumb3_rz",
         *(f"{f}1_ry" for f in FINGERS), *(f"{f}{k}_rz" for f in FINGERS for k in (1, 2, 3)),
         "upleg_twist", "upleg_ry", "upleg_rz", "knee_bend", "lowleg_twist", "foot_bend", "foot_lean0",
         "ball_bend"]
BODY_POSE = [*POSE, "root_tx", "root_ty", "root_tz", "root_rx", "root_ry", "root_rz",
             *(f"spine_{k}{i}" for k in ("twist", "lean", "bend") for i in (0, 1)),
             *(f"{s}_{p}" for s in "lr" for p in LIMBS)]
# Joints that `crates/core/src/body.rs` places the limbs by. The right limbs mirror the left.
JOINTS = ["root", "l_uparm", "l_lowarm", "l_wrist", "l_upleg", "l_lowleg", "l_foot", "l_subtalar", "l_ball"]
# Bone lengths a scene may change (`crates/core/src/build.rs`): MHR's parameters, and how many cm one of them adds.
# A hand is a power of two of its length, 17.8 cm from the wrist to the tip of the middle finger.
BUILD = {"shoulders": (["scale_shoulder_width"], 20.0), "hips": (["scale_hip_width"], 20.0),
         "torso": (["scale_spine_length"], 10.0), "neck": (["scale_neck_length"], 10.0),
         "upper_arms": (["scale_uparms"], 10.0), "forearms": (["scale_lowarms"], 10.0),
         "thighs": (["scale_uplegs"], 10.0), "shins": (["scale_lowlegs"], 10.0),
         "hands": (["scale_l_hands", "scale_r_hands"], 17.8)}
SKIN, EYE_L, EYE_R, TEETH, TONGUE, CAVITY, TISSUE = range(7)
EYE_RADIUS = 1.21
ARCH = 0.215  # dental arch curvature, 1/cm
EPS = 1e-4  # cm; smaller blendshape offsets are dropped


def names():
    from mhr import FACE_EXPRESSION_NAMES
    return list(FACE_EXPRESSION_NAMES)


def write(path, arrays, meta):
    head, blob = {}, bytearray()
    for k, a in arrays.items():
        a = np.ascontiguousarray(a)
        kind = {"f": "f32", "i": "u32", "u": "u32"}[a.dtype.kind]
        if a.dtype.itemsize == 2:
            kind = {"i": "i16", "u": "u16"}[a.dtype.kind]
        a = a.astype({"f32": "<f4", "u32": "<u4", "i16": "<i2", "u16": "<u2"}[kind])
        head[k] = {"type": kind, "shape": list(a.shape), "offset": len(blob)}
        blob += a.tobytes()
        blob += bytes(-len(blob) % 4)
    h = json.dumps({"meta": meta, "arrays": head}, separators=(",", ":")).encode()
    h += b" " * (-(12 + len(h)) % 4)
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(path).write_bytes(b"SNEW" + np.array([1, len(h)], "<u4").tobytes() + h + blob)
    print(f"{path}: {(len(h) + len(blob) + 12) / 1e6:.1f} MB")


def normals(v, f):
    c = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n = np.zeros_like(v)
    for k in range(3):
        np.add.at(n, f[:, k], c)
    return n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-12)


def loops(faces):
    """Ordered boundary loops of a triangle set."""
    directed = {(int(a), int(b)) for t in faces for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0]))}
    nxt = {a: b for a, b in directed if (b, a) not in directed}
    out = []
    while nxt:
        start, cur = next(iter(nxt.items()))
        loop = [start]
        del nxt[start]
        while cur != start and cur in nxt:
            loop.append(cur)
            cur = nxt.pop(cur)
        out.append(loop)
    return sorted(out, key=len, reverse=True)


def smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


class Extra:
    """Generated vertices that ride on the MHR shapes."""

    def __init__(self, first, nshapes):
        self.first, self.ns = first, nshapes
        self.v, self.f, self.region, self.d, self.ao, self.skin = [], [], [], [], [], []

    def add(self, verts, faces, region, deltas, ao=1.0, skin=None):
        """`skin` is the joints and weights of every vertex; without it they follow the head."""
        base = self.first + sum(len(x) for x in self.v)
        self.skin.append(skin)
        self.v.append(np.asarray(verts, float))
        self.f.append(np.asarray(faces, int) + base)
        self.region.append(np.full(len(verts), region))
        self.d.append(deltas)
        self.ao.append(np.broadcast_to(ao, len(verts)))


def garment_weights(g, indices, weights, joints):
    """Cloth follows the skin under it, except that sleeves and trouser legs stop short of the hands and feet."""
    dense = np.zeros((len(indices), len(joints)))
    np.add.at(dense, (np.arange(len(indices))[:, None], indices), weights)
    w = g.on(dense)
    before = w.copy()
    for side in "lr":
        for stop, beyond in (("foot", ("talocrural", "subtalar", "transversetarsal", "ball")),
                             ("wrist_twist", ("wrist", "thumb", "index", "middle", "ring", "pinky"))):
            cols = [i for i, n in enumerate(joints) if n.startswith(tuple(f"{side}_{b}" for b in beyond)) and n != f"{side}_{stop}"]
            w[:, joints.index(f"{side}_{stop}")] += w[:, cols].sum(1)
            w[:, cols] = 0
    g.kept = np.abs(w - before).max(1) < 1e-7  # still weighted exactly like the skin
    idx = np.argsort(-w, axis=1, kind="stable")[:, :8]
    w = np.take_along_axis(w, idx, 1)
    return idx, w / w.sum(1, keepdims=True)


def ellipsoid(c, r, nu, nv):
    u, w = np.linspace(0, 2 * np.pi, nu, endpoint=False), np.linspace(0, np.pi, nv)
    p = np.array([[np.sin(b) * np.cos(a), np.cos(b), np.sin(b) * np.sin(a)] for b in w for a in u])
    f = []
    for j in range(nv - 1):
        for i in range(nu):
            a, b = j * nu + i, j * nu + (i + 1) % nu
            f += [[a, b, a + nu], [b, b + nu, a + nu]]
    return np.asarray(c) + p * np.asarray(r), np.array(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("assets"); ap.add_argument("out"); ap.add_argument("--fixture")
    ap.add_argument("--body", action="store_true")
    a = ap.parse_args()
    src = pathlib.Path(a.assets)
    rig, lod = np.load(src / "rig.npz"), np.load(src / "lod1.npz")
    ex = names()
    X = {n: 45 + i for i, n in enumerate(ex)}
    joints, params = [list(map(str, rig[k])) for k in ("joint_names", "parameter_names")]
    V, F = lod["base_shape"].astype(float), lod["faces"].astype(int)
    S = lod["shape_vectors"].astype(float)
    J = np.stack([bind_position(m) for m in rig["inverse_bind_pose"]])

    pose = BODY_POSE if a.body else POSE

    if not a.body:  # Crop to a bust.
        keep = (V[:, 1] > 128) & (np.abs(V[:, 0]) < 42)
        F = F[keep[F].all(1)]

    # The caps are fans whose edges stretch between opposite lids or lips.
    def longest(f, v):
        t = v[f]
        return np.linalg.norm(t - np.roll(t, 1, 1), axis=2).max(1)

    mid = V[F].mean(1)
    cap = np.zeros(len(F), bool)
    for j, side in (("l_eye", "_L"), ("r_eye", "_R")):
        cap[grow_fan(F, mid, S[X["eyesClosed" + side]], J[joints.index(j)])] = True
    opened = V + S[X["jawDrop"]]
    near = (np.abs(mid[:, 0]) < 4) & (np.abs(mid[:, 1] - 155) < 4) & (mid[:, 2] > 8)
    cap |= near & (longest(F, opened) - longest(F, V) > 0.8)
    rims = loops(F[cap])
    F = F[~cap]
    mouth = max(rims, key=lambda r: -abs(V[r, 1].mean() - 155) - abs(V[r, 0].mean()))
    print("rim sizes", [len(r) for r in rims], "mouth", len(mouth), "caps", int(cap.sum()))

    figure, clothes = (V, F, S), dress.garments(V, F) if a.body else []
    if a.body:
        F = dress.bare_skin(V, F)
    used = np.unique(F)
    remap = np.full(len(V), -1)
    remap[used] = np.arange(len(used))
    mouth = remap[mouth]
    F, V, S = remap[F], V[used], S[:, used]
    si, sw = lod["skin_indices"][used], lod["skin_weights"][used].astype(float)
    region, offset, edge = [np.zeros(len(V), int)], [np.zeros_like(V)], [np.zeros(len(V))]
    for g in clothes:
        F = np.r_[F, g.faces + len(V)]
        V, S = np.r_[V, g.on(figure[0])], np.concatenate([S, np.stack([g.on(s) for s in figure[2]])], 1)
        gi, gw = garment_weights(g, lod["skin_indices"], lod["skin_weights"], joints)
        si, sw = np.r_[si, gi], np.r_[sw, gw]
        region.append(np.full(len(g.a), g.region)); offset.append(g.offset); edge.append(g.edge)
    offset, edge = np.concatenate(offset), np.concatenate(edge)
    nmhr, head = len(V), joints.index("c_head")

    e = Extra(nmhr, len(S))
    zero = lambda n: np.zeros((len(S), n, 3))

    def follow(anchor, n):
        """Move with the average identity offset around an anchor point."""
        w = np.exp(-((V - anchor) ** 2).sum(1) / 1.5 ** 2)
        d = zero(n)
        d[:45] = np.einsum("v,svk->sk", w / w.sum(), S[:45])[:, None]
        return d

    # Eyeballs: fixed spheres. The shader turns the iris, so gaze needs no geometry.
    eyes, lashes = [], []
    for j, reg, side in (("l_eye", EYE_L, "_L"), ("r_eye", EYE_R, "_R")):
        c0 = J[joints.index(j)]
        rim = [r for r in rims if remap[r[0]] >= 0 and np.linalg.norm(V[remap[r]].mean(0) - c0) < 2.5]
        pts = V[remap[max(rim, key=len)]]
        shut = pts + S[X["eyesClosed" + side]][remap[max(rim, key=len)]]
        allp = np.r_[pts, shut]
        c = c0.copy()
        for _ in range(200):  # rest the lids just on the eyeball
            d = c - allp
            L = np.linalg.norm(d, axis=1, keepdims=True)
            c += (d / L * (EYE_RADIUS - L)).mean(0)
        print(j, "joint", c0.round(2), "fitted", c.round(2), "lid gap", np.abs(np.linalg.norm(allp - c, axis=1) - EYE_RADIUS).max().round(3))
        eyes.append(c)
        v, f = ellipsoid(c, [EYE_RADIUS] * 3, 48, 32)
        e.add(v, f, reg, follow(c, len(v)))
        # Lining: the lid rim swept behind the eyeball surface, closing the corners.
        loop = remap[max(rim, key=len)]
        k, back = len(loop), c + [0, 0, -0.35]
        inner = back + (V[loop] - back) * 0.72
        lining = [[i, k + i, (i + 1) % k] for i in range(k)] + [[(i + 1) % k, k + i, k + (i + 1) % k] for i in range(k)]
        e.add(np.r_[V[loop], inner], lining, TISSUE, np.concatenate([S[:, loop], S[:, loop] * 0.75], 1), np.repeat([0.75, 0.35], k))
        lashes.append(loop)

    # Lower-jaw motion: rigid fit of the chin for each jaw shape.
    chin = np.argsort(np.linalg.norm(V - [0, 151.5, 12.5], axis=1))[:150]
    jaw = J[joints.index("c_jaw")]

    def jaw_deltas(v, n):
        d = follow(v.mean(0), n)
        for s in ("jawDrop", "jawSidewaysLeft", "jawSidewaysRight", "jawThrust"):
            P, Q = V[chin], V[chin] + S[X[s]][chin]
            U, _, Vt = np.linalg.svd((P - P.mean(0)).T @ (Q - Q.mean(0)))
            R = (U @ np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))]) @ Vt).T
            d[X[s]] = (v - P.mean(0)) @ R.T + Q.mean(0) - v
        return d

    # Mouth cavity: the lip rim swept back into the head.
    rings, depth, faces, dl = [V[mouth]], [0.0, 0.5, 1.4, 3.0, 4.6], [], [S[:, mouth]]
    n = len(mouth)
    centre = V[mouth].mean(0) + [0, 0, -4.8]
    for t in depth[1:]:
        k = t / depth[-1]
        p = V[mouth] * (1 - k) + (centre + (V[mouth] - V[mouth].mean(0)) * [0.55, 1, 0.3]) * k
        p[:, 1] += np.sin(k * np.pi) * 1.5 * upper(mouth, S, X)
        rings.append(p)
        dl.append(S[:, mouth] * (1 - 0.6 * k))
    for r in range(len(depth) - 1):
        for i in range(n):
            q = [r * n + i, r * n + (i + 1) % n, (r + 1) * n + i, (r + 1) * n + (i + 1) % n]
            faces += [[q[0], q[2], q[1]], [q[1], q[2], q[3]]]
    last = (len(depth) - 1) * n
    pts = np.r_[np.concatenate(rings), [rings[-1].mean(0)]]
    faces += [[last + i, len(pts) - 1, last + (i + 1) % n] for i in range(n)]
    dl = np.concatenate(dl + [dl[-1].mean(1, keepdims=True)], 1)
    ao = np.r_[np.repeat([1, .55, .3, .15, .08], n), .05]
    e.add(pts, faces, CAVITY, dl, ao)

    # Teeth: rounded boxes along a parabolic arch behind the lips.
    lip = V[mouth]
    front, line = lip[:, 2].max(), lip[:, 1].mean()
    widths = [0.84, 0.68, 0.76, 0.70, 0.68, 0.98]
    for up in (1, -1):
        s, scale = 0.0, 1.0 if up == 1 else 0.86
        vs, fs = [], []
        for w in widths:
            w *= scale
            s += w / 2
            for sd in (1, -1):
                x = arch_x(s)
                z = front - 1.05 - (0.10 if up == -1 else 0.0) - ARCH * x * x
                nx = np.array([0.33 * x, 0, 1]); nx /= np.linalg.norm(nx)
                tx = np.array([nx[2], 0, -nx[0]])
                h = (0.98 if w > 0.75 * scale else 0.86) * (1 if up == 1 else 0.9)
                v, f = ellipsoid([0, 0, 0], [1, 1, 1], 14, 9)
                v = np.sign(v) * np.abs(v) ** 0.5  # superellipsoid: tooth-like box
                y0 = line + (0.20 if up == 1 else -0.55)
                v = np.array([sd * x, y0, z]) * [1, 1, 1] + v[:, :1] * w * 0.495 * tx * [1, 1, sd] + \
                    v[:, 1:2] * np.array([0, h / 2, 0]) + v[:, 2:3] * 0.26 * nx * [sd, 1, 1]
                if np.linalg.det(np.c_[tx * [1, 1, sd], [0, 1, 0], nx * [sd, 1, 1]]) < 0:
                    f = f[:, ::-1]
                fs.append(f + len(vs) * len(v)); vs.append(v)
            s += w / 2 + 0.01
        v, f = np.concatenate(vs), np.concatenate(fs)
        e.add(v, f, TEETH, follow(v.mean(0), len(v)) if up == 1 else jaw_deltas(v, len(v)), 0.75)
        # Gum: a smooth band that hides the tooth roots.
        xs = np.linspace(-3.0, 3.0, 40)
        g, gf = [], []
        for x in xs:
            z = front - 1.10 - (0.10 if up == -1 else 0) - ARCH * x * x
            for k in range(8):
                t = 2 * np.pi * k / 8
                g.append([x, line + up * (1.02 if up == 1 else 1.22) + 0.36 * np.sin(t), z + 0.34 * np.cos(t)])
        for i in range(len(xs) - 1):
            for k in range(8):
                q = [i * 8 + k, i * 8 + (k + 1) % 8, (i + 1) * 8 + k, (i + 1) * 8 + (k + 1) % 8]
                gf += [[q[0], q[2], q[1]], [q[1], q[2], q[3]]]
        g = np.array(g)
        e.add(g, gf, TONGUE, follow(g.mean(0), len(g)) if up == 1 else jaw_deltas(g, len(g)), 0.5)
    v, f = ellipsoid([0, line - 0.95, front - 3.6], [1.75, 0.55, 2.2], 28, 16)
    e.add(v, f, TONGUE, jaw_deltas(v, len(v)), 0.45)

    for side, sign in (("l", 1), ("r", -1)) if a.body else ():
        for reg, v, f in dress.shoe():
            v, f = v * [sign, 1, 1], f[:, ::sign]
            w = np.exp(-((figure[0] - v.mean(0)) ** 2).sum(1) / 4.0 ** 2)
            d = zero(len(v))
            # Shoes follow the foot's shape sideways only, so that every identity stands on the same floor.
            d[:45] = np.einsum("v,svk->sk", w / w.sum(), figure[2][:45])[:, None] * [1, 0, 1]
            toes = smooth(5.5, 9.5, v[:, 2])
            idx, wts = np.zeros((len(v), 8), int), np.zeros((len(v), 8))
            idx[:, :2] = joints.index(f"{side}_transversetarsal"), joints.index(f"{side}_ball")
            wts[:, :2] = np.c_[1 - toes, toes]
            e.add(v, f, reg, d, skin=(idx, wts))

    ev, ed = np.concatenate(e.v), np.concatenate(e.d, 1)
    ef = np.concatenate(e.f)
    allv, allf, alls = np.r_[V, ev], np.r_[F, ef], np.concatenate([S, ed], 1)
    region = np.concatenate([*region, *e.region])
    worn = np.r_[offset, np.zeros_like(ev)]
    esi, esw = np.zeros((len(ev), 8), int), np.zeros((len(ev), 8))
    esi[:, 0], esw[:, 0] = head, 1
    at = 0
    for v, skin in zip(e.v, e.skin):
        if skin:
            esi[at:at + len(v)], esw[at:at + len(v)] = skin
        at += len(v)
    si, sw = np.r_[si, esi], np.r_[sw, esw]

    # Paint: lips by distance from the mouth opening.
    d = np.sqrt(((V[:, None] - V[mouth][None]) ** 2).sum(2)).min(1)
    half = np.abs(V[mouth][:, 0]).max()
    taper = np.sqrt(np.clip(1 - (V[:, 0] / (half * 1.06)) ** 2, 0, 1))
    is_up = V[:, 1] > line
    width = np.where(is_up, 0.80, 0.98) * taper
    lips = np.where(taper > 0, 1 - smooth(width * 0.82, width * 1.05 + 1e-3, d), 0)

    lips[region[:nmhr] != SKIN] = edge[region[:nmhr] != SKIN]  # cloth has no lips; its shader needs the seams

    n0 = normals(allv + worn, allf)
    ao = np.r_[np.ones(nmhr), np.concatenate(e.ao)]
    with tempfile.TemporaryDirectory() as td:
        so = pathlib.Path(td) / "ao.so"
        subprocess.run(["gcc", "-O3", "-march=native", "-ffast-math", "-shared", "-fPIC", "-o", so,
                        pathlib.Path(__file__).with_name("ao.c"), "-lm"], check=True)
        lib = ctypes.CDLL(str(so))
        vv, nn, ff = (V + offset).astype("f4"), n0[:nmhr].astype("f4"), F.astype("i4")
        res, reach = np.zeros(nmhr, "f4"), 6.0
        ptr = lambda x, t: np.ascontiguousarray(x).ctypes.data_as(ctypes.POINTER(t))
        low, high = vv[ff].min(1), vv[ff].max(1)
        # Work in blocks, each against only the triangles that its rays can reach.
        blocks = defaultdict(list)
        for i, key in enumerate(map(tuple, (vv // 8).astype(int))):
            blocks[key].append(i)
        for block in map(np.array, blocks.values()):
            p = vv[block]
            near = ((low < p.max(0) + reach + 0.1) & (high > p.min(0) - reach - 0.1)).all(1)
            # The caller's vertices come first, then the corners of the triangles.
            pts, tri = np.r_[p, vv[ff[near]].reshape(-1, 3)], len(p) + np.arange(near.sum() * 3, dtype="i4").reshape(-1, 3)
            part = np.zeros(len(p), "f4")
            lib.ao(ptr(pts, ctypes.c_float), ptr(nn[block], ctypes.c_float), len(p), ptr(tri, ctypes.c_int), len(tri), 64,
                   ctypes.c_float(reach), ptr(part, ctypes.c_float))
            res[block] = part
    ao[:nmhr] = res

    # Pose correctives: only components driven by the joints we expose.
    PT = rig["parameter_transform"]
    cols = [params.index(p) for p in pose]
    driven = sorted({int(i) // 7 for c in cols for i in np.nonzero(PT[:, c])[0]})
    rows, inp = rig["0.sparse_indices"]
    sel = np.isin(inp // 6 + 2, driven)
    comps = np.unique(rows[sel])

    def corrective(c):
        whole = lod["corrective_blendshapes"][c].astype(float)
        return np.concatenate([whole[used], *(g.on(whole) for g in clothes)])

    lod = {k: lod[k] for k in ("corrective_blendshapes",)}  # a lazy archive would decompress it every time
    CB = {int(c): corrective(c) for c in comps}
    comps = np.array([c for c in comps if np.abs(CB[int(c)]).max() > 1e-6])
    sel &= np.isin(rows, comps)
    order = np.searchsorted(comps, rows[sel])

    def sparse(prefix, shapes):
        off, idx, val, unit = [0], [], [], []
        for s in shapes:
            k = np.nonzero(np.abs(s).max(1) > EPS)[0]
            unit.append(np.abs(s).max() / 32767 or 1.0)
            idx.append(k); off.append(off[-1] + len(k))
            val.append(np.round(s[k] / unit[-1]) if a.body else s[k])
        out = {f"{prefix}_offsets": np.array(off, "u4"), f"{prefix}_indices": np.concatenate(idx).astype("u2" if a.body else "u4"),
               f"{prefix}_values": np.concatenate(val).astype("i2" if a.body else "f4")}
        return out | ({f"{prefix}_unit": np.array(unit, "f4")} if a.body else {})

    jp = [(int(i) , c, float(PT[i, col])) for c, col in enumerate(cols) for i in np.nonzero(PT[:, col])[0]]
    arrays = dict(
        base=allv.astype("f4"), faces=allf.astype("u4"), region=region.astype("u4"),
        paint=np.c_[np.r_[lips, np.zeros(len(ev))], ao].astype("f4"),
        skin_indices=si.astype("u4"), skin_weights=np.where(sw > 1e-5, sw, 0).astype("f4"),
        **sparse("shape", alls), **sparse("corr", (CB[int(c)] for c in comps)),
        corr_rows=order.astype("u4"), corr_inputs=inp[sel].astype("u4"), corr_weights=rig["0.sparse_weight"][sel].astype("f4"),
        joint_offsets=rig["joint_offsets"].astype("f4"), joint_prerot=rig["joint_prerotations"].astype("f4"),
        joint_parents=np.where(rig["joint_parents"] < 0, 0xFFFFFFFF, rig["joint_parents"].astype("i8")).astype("u4"),
        inverse_bind=rig["inverse_bind_pose"].astype("f4"),
        param_joint=np.array([x[0] for x in jp], "u4"), param_index=np.array([x[1] for x in jp], "u4"),
        param_value=np.array([x[2] for x in jp], "f4"),
        eye_centers=np.array(eyes, "f4"), lid_rim_l=lashes[0].astype("u4"), lid_rim_r=lashes[1].astype("u4"),
    )
    meta = dict(source="MHR v1 LOD1 (Apache-2.0, Meta Platforms, Inc.)", identity_count=45,
                expressions=ex, pose=pose, mhr_vertices=len(used), head_joint=head)
    if a.body:
        arrays["worn"] = worn.astype("f4")
        hung = np.zeros_like(allv)
        hung[len(used):nmhr] = np.concatenate([g.hung for g in clothes])
        arrays |= sparse("hung", [hung])
        arrays |= sparse("breath", [dress.breath(allv) * (np.arange(len(allv)) < nmhr)[:, None]])
        grow = [(int(i), k, float(PT[i, params.index(p)]) / cm) for k, (ps, cm) in enumerate(BUILD.values())
                for p in ps for i in np.nonzero(PT[:, params.index(p)])[0]]
        arrays |= dict(build_joint=np.array([x[0] for x in grow], "u4"), build_index=np.array([x[1] for x in grow], "u4"),
                       build_value=np.array([x[2] for x in grow], "f4"))
        meta |= dict(floor=dress.FLOOR, joints={n: joints.index(n) for n in JOINTS}, build=list(BUILD))
    write(a.out, arrays, meta)
    print("vertices", len(allv), "from MHR", nmhr, "faces", len(allf), "corrective components", len(comps))

    if a.fixture:
        import torch
        from mhr import MHR
        torch.manual_seed(7)
        model = MHR.from_files(folder=src, device="cpu", lod=1)
        B = 6
        ident, expr = 0.8 * torch.randn(B, 45), torch.rand(B, 72) * (torch.rand(B, 72) > 0.7)
        pose = torch.zeros(B, 204)
        ang = 0.6 * (torch.rand(B, len(cols)) - 0.5) * 2
        ident[0] = 0; expr[0] = 0; ang[0] = 0
        pose[:, cols] = ang
        if a.body:
            build = 3.0 * (torch.rand(B, len(BUILD)) - 0.5) * 2
            build[:2] = 0
            for k, (ps, cm) in enumerate(BUILD.values()):
                by = build[:, k:k + 1] / cm
                pose[:, [params.index(p) for p in ps]] = torch.log2(1 + by) if "hands" in ps[0] else by
        with torch.no_grad():
            out, _ = model(ident, pose, expr)
        out = out.numpy()
        arrays = dict(identity=ident.numpy(), expression=expr.numpy(), pose=ang.numpy())
        if a.body:
            # Cloth rides on the skin it was cut from, so undressed it must sit where MHR puts that skin.
            at, row = np.arange(len(used)), used
            for g, first in zip(clothes, np.cumsum([len(used), *(len(g.a) for g in clothes)])):
                own = np.nonzero((g.t == 0) & g.kept)[0]
                at, row = np.r_[at, first + own], np.r_[row, g.a[own]]
            arrays |= dict(build=build.numpy(), index=at[::6].astype("u4"), vertices=out[:, row[::6]])
        else:
            arrays["vertices"] = out[:, used]
        write(a.fixture, arrays, dict(source="mhr.MHR, PyTorch"))


def grow_fan(F, mid, shut, eye):
    """Triangles of the flat fan over an eye.

    Fan triangles join the upper lid, which drops in a blink, to the lower lid, which
    does not. Start at the pupil and grow across every edge that joins the two.
    """
    edges = defaultdict(list)
    for i, t in enumerate(F):
        for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            edges[min(a, b), max(a, b)].append(i)
    front = np.where(mid[:, 2] > eye[2], np.linalg.norm(mid[:, :2] - eye[:2], axis=1), np.inf)
    seen, todo = {int(front.argmin())}, [int(front.argmin())]
    while todo:
        t = F[todo.pop()]
        for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            if np.linalg.norm(shut[a] - shut[b]) > 0.17:
                for k in edges[min(a, b), max(a, b)]:
                    if k not in seen:
                        seen.add(k)
                        todo.append(k)
    return sorted(seen)


def upper(mouth, S, X):
    """+1 for upper-lip rim vertices, -1 for lower: only the lower lip follows the jaw."""
    drop = np.linalg.norm(S[X["jawDrop"]][mouth], axis=1)
    return np.where(drop < (drop.min() + drop.max()) / 2, 1.0, -1.0)


def arch_x(s):
    """x on z = -ARCH x^2 at arc length s."""
    x = np.linspace(0, 4, 4000)
    L = np.r_[0, np.cumsum(np.hypot(np.diff(x), np.diff(ARCH * x * x)))]
    return float(np.interp(s, L, x))


def bind_position(m):
    """World position of a joint from its inverse bind state (t, q, s)."""
    t, q, s = m[:3], m[3:7] / np.linalg.norm(m[3:7]), m[7]
    v = -t / s
    ax = -q[:3]
    return v + 2 * (q[3] * np.cross(ax, v) + np.cross(ax, np.cross(ax, v)))


if __name__ == "__main__":
    main()
