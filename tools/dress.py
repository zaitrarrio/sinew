"""Clothes for the body asset: a sweater, trousers and shoes, as meshes that ride on MHR's rig.

Each garment starts as a cut-out of MHR's own skin, so it inherits the skin's weights, shapes and pose correctives.
It is then pushed away from the body and smoothed. Shoes are lofted. Covered skin is left out of the asset.

Positions are MHR's bind pose in cm. Measurements were set by eye.
"""
import numpy as np

SWEATER, TROUSERS, SHOE, SOLE = 7, 8, 9, 10
FLOOR = -1.4  # underside of the soles
HEM = 86.5  # the sweater's lower edge
TURNED = 0.45  # how far off the skin a turned-in edge ends, as a share of the edge itself
WRIST, FOREARM = np.array([54.0, 111.3, 13.2]), np.array([0.709, -0.429, 0.559])  # the left one


def smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def unit(v):
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-12)


def normals(v, f):
    n = np.zeros_like(v)
    c = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    for k in range(3):
        np.add.at(n, f[:, k], c)
    return unit(n)


def collar(p):
    """Distance outside the neck opening. The shader's `cloth` draws the same line on the head asset."""
    around = (np.hypot(p[:, 0] / 8.3, (p[:, 2] + 0.6) / 7.6) - 1) * 7.6
    below = 151.5 - p[:, 1] - 0.8 * np.maximum(p[:, 2] - 1, 0)
    return np.maximum(np.minimum(around, below), 143 - p[:, 1])


def cuff(p):
    """Distance up the sleeve from the wrist; negative on the hand."""
    return -((np.c_[np.abs(p[:, 0]), p[:, 1:]] - WRIST) @ FOREARM)


def cut(faces, field):
    """The part of a surface where `field` is positive, cut cleanly through its triangles.

    Returns faces over new vertices, and each new vertex as (a, b, t): the point t of the way from a to b.
    """
    made, corners, out = {}, [], []

    def corner(a, b, t):
        key = (a, b)
        if key not in made:
            made[key] = len(corners)
            corners.append((a, b, t))
        return made[key]

    def crossing(a, b):
        a, b = min(a, b), max(a, b)
        return corner(a, b, float(np.clip(field[a] / (field[a] - field[b]), 0.05, 0.95)))

    for tri in faces:
        loop = []
        for a, b in zip(tri, np.roll(tri, -1)):
            if field[a] > 0:
                loop.append(corner(int(a), int(a), 0.0))
            if (field[a] > 0) != (field[b] > 0):
                loop.append(crossing(int(a), int(b)))
        out += [[loop[0], loop[i], loop[i + 1]] for i in range(1, len(loop) - 1)]
    a, b, t = zip(*corners)
    return np.array(out), np.array(a), np.array(b), np.array(t)


def rim_edges(faces):
    """Directed edges with a triangle on one side only."""
    e = {(int(a), int(b)) for t in faces for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0]))}
    return [(a, b) for a, b in e if (b, a) not in e]


def relax(x, faces, rounds, fixed=None):
    """Move every vertex half way to the average of its neighbours, `rounds` times."""
    e = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    e = np.unique(np.sort(e, axis=1), axis=0)
    n = np.zeros(len(x))
    np.add.at(n, e.ravel(), 1)
    for _ in range(rounds):
        s = np.zeros_like(x)
        np.add.at(s, e[:, 0], x[e[:, 1]])
        np.add.at(s, e[:, 1], x[e[:, 0]])
        y = 0.5 * (x + s / n[:, None])
        x = y if fixed is None else np.where(fixed[:, None], x, y)
    return x


class Garment:
    """Cloth cut from the body: vertices (a, b, t) on its skin, and how far each stands off it.

    `field` gives the distance inside the garment's edge, `ease` how loose it is at each point, and `hang` what
    its weight adds, which is kept in `hung`.
    """

    def __init__(self, V, F, region, field, ease, hang=None):
        self.region = region
        self.faces, self.a, self.b, self.t = cut(F, field(V))
        skin = self.on(V)
        rim = rim_edges(self.faces)
        fixed = np.zeros(len(skin), bool)
        fixed[np.array(rim).ravel()] = True
        out = unit(relax(normals(skin, self.faces), self.faces, 6))
        gap = ease(skin)
        cloth = relax(skin + out * gap[:, None], self.faces, 10, fixed)
        away = ((cloth - skin) * out).sum(1)
        cloth += out * np.maximum(0.75 * gap - away, 0)[:, None]
        self.hung = relax(hang(cloth), self.faces, 12) if hang else np.zeros_like(cloth)
        cloth += self.hung
        self.offset = cloth - skin
        self.edge = np.where(fixed, 0, np.maximum(field(cloth), 0))  # cm to the nearest opening
        # Turn the edge in, so that an opening shows the thickness of the cloth.
        ring = {v: len(skin) + i for i, v in enumerate(sorted({v for e in rim for v in e}))}
        turned = np.array(list(ring))
        self.faces = np.r_[self.faces, [[b, a, ring[a]] for a, b in rim], [[b, ring[a], ring[b]] for a, b in rim]]
        self.a, self.b, self.t = (np.r_[x, x[turned]] for x in (self.a, self.b, self.t))
        self.edge = np.r_[self.edge, np.zeros(len(turned))]
        self.offset, self.hung = (np.r_[x, x[turned] * TURNED] for x in (self.offset, self.hung))

    def on(self, x):
        """A per-vertex quantity of the body, read where this garment's vertices sit."""
        t = self.t.reshape(-1, *[1] * (x.ndim - 1))
        return x[self.a] * (1 - t) + x[self.b] * t


def drape(p):
    """Cloth hangs from the chest and shoulder blades instead of following the body back in below them.

    `crates/core/src/cloth.rs` does the same for people of other shapes.
    """
    on = (1 - smooth(17, 23, np.abs(p[:, 0]))) * smooth(137, 130, p[:, 1])
    flat = p[:, [0, 2]] + [0, 1.5]
    r, turn = np.linalg.norm(flat, axis=1), np.arctan2(flat[:, 0], flat[:, 1])
    push = np.zeros(len(p))
    for i in np.nonzero(on)[0]:
        above = (p[:, 1] > p[i, 1]) & (p[:, 1] < 137) & (np.abs(p[:, 0]) < 19)
        wide = np.abs((turn[above] - turn[i] + np.pi) % (2 * np.pi) - np.pi)
        fall = r[above] - 0.10 * (p[above, 1] - p[i, 1]) - 20 * wide ** 2
        push[i] = np.clip(fall.max(initial=0) - r[i], 0, 6) * on[i]
    move = np.zeros_like(p)
    move[:, [0, 2]] = flat / r[:, None] * push[:, None]
    return move


def garments(V, F):
    def sweater_ease(p):
        trunk = 1 - smooth(16, 24, np.abs(p[:, 0]))
        loose = 1.0 + trunk * (0.55 * smooth(122, 104, p[:, 1]) - 0.35 * smooth(HEM + 5, HEM, p[:, 1]))
        loose = 0.32 + (loose - 0.32) * smooth(0, 7, collar(p))
        return loose - 0.45 * smooth(7, 1, cuff(p))

    def trouser_ease(p):
        return np.interp(p[:, 1], [8, 16, 30, 46, 66, 80, 88, 98], [2.5, 2.3, 1.3, 1.3, 1.0, 0.8, 0.5, 0.4])

    def sweater(p):
        return np.minimum(np.minimum(collar(p), cuff(p)), p[:, 1] - HEM)

    def trousers(p):  # longer at the heel, and not on the hands, which hang as low
        return np.minimum(np.minimum(97.5 - p[:, 1], p[:, 1] - 4.0 - 0.35 * (p[:, 2] + 11)), 34 - np.abs(p[:, 0]))

    return [Garment(V, F, SWEATER, sweater, sweater_ease, drape), Garment(V, F, TROUSERS, trousers, trouser_ease)]


def bare_skin(V, F):
    """Skin faces that stay: the head, the neck to just inside the collar, and the hands to just inside the cuffs."""
    neck = (collar(V) < 2.5) & (V[:, 1] > 138)
    hand = (cuff(V) < 3.5) & (V[:, 1] > 95) & (np.abs(V[:, 0]) > 40)
    return F[(neck | hand)[F].all(1)]


# The left shoe: z, inner and outer x, and the height of the upper, from heel to toe.
LAST = np.array([
    [-13.7, 16.4, 20.9, 5.0], [-11.0, 15.5, 22.0, 6.6], [-7.0, 14.6, 23.0, 8.4], [-3.0, 14.5, 24.0, 8.8],
    [1.0, 14.7, 25.1, 8.0], [5.0, 14.8, 25.8, 6.2], [9.0, 15.1, 25.3, 5.0], [12.0, 15.7, 24.0, 4.5], [15.4, 16.5, 22.4, 4.0],
])


def shoe():
    """The left shoe as (region, vertices, faces) for its upper and its sole."""
    heel, toe = LAST[0, 0], LAST[-1, 0]
    z = heel + (toe - heel) * (1 - np.cos(np.linspace(0.008, 0.992, 40) * np.pi)) / 2
    inner, outer, top = (np.interp(z, LAST[:, 0], LAST[:, k]) for k in (1, 2, 3))
    for _ in range(3):  # round off the table's corners
        inner, outer, top = (np.r_[x[0], (x[:-2] + 2 * x[1:-1] + x[2:]) / 4, x[-1]] for x in (inner, outer, top))
    mid, half = (inner + outer) / 2, (outer - inner) / 2
    def rounded(d, r):  # height of a quarter ellipse whose end is `d` away
        return np.sqrt(np.clip(1 - ((r - d) / r).clip(0, 1) ** 2, 0, 1))

    plan = rounded(z - heel, 4.0) ** 0.8 * rounded(toe - z, 6.0) ** 0.7
    domed = rounded(toe - z, 3.2) * rounded(z - heel, 0.9)

    def loft(ring, closed):
        n, k = ring.shape[:2]
        f = [[i * k + j, i * k + (j + 1) % k, (i + 1) * k + j] for i in range(n - 1) for j in range(k if closed else k - 1)]
        f += [[i * k + (j + 1) % k, (i + 1) * k + (j + 1) % k, (i + 1) * k + j]
              for i in range(n - 1) for j in range(k if closed else k - 1)]
        for row, flip in ((0, -1), (n - 1, 1)):  # close the ends
            f += [[row * k, row * k + j, row * k + j + 1][::flip] for j in range(1, k - 1)]
        return ring.reshape(-1, 3), np.array(f)

    a = np.linspace(0, np.pi, 19)
    wide, high = np.sign(np.cos(a)) * np.abs(np.cos(a)) ** 0.75, np.sin(a) ** 0.8
    upper = np.stack([np.c_[m + h * p * wide, 0.3 + (t - 0.3) * (0.35 + 0.65 * d) * high, np.full(len(a), zz)]
                      for m, h, p, t, d, zz in zip(mid, half, plan, top, domed, z)])
    edge = np.array([[1.0, 1.0], [1.0, FLOOR + 0.35], [0.96, FLOOR + 0.05], [0.90, FLOOR]])
    section = np.r_[edge, edge[::-1] * [-1, 1]][::-1]
    sole = np.stack([np.c_[m + (h + 0.35) * p * section[:, 0], section[:, 1], np.full(len(section), zz)]
                     for m, h, p, zz in zip(mid, half, plan, z + 0.35 * (2 * (z - heel) / (toe - heel) - 1))])
    return [(SHOE, *loft(upper, False)), (SOLE, *loft(sole, True))]


def breath(V):
    """How far a full breath moves each point of the trunk: the chest up and out, the belly out."""
    side, y, z = np.abs(V[:, 0]), V[:, 1], V[:, 2]
    trunk = 1 - smooth(13, 21, side)
    front = smooth(-3, 8, z)
    chest = np.exp(-((y - 130) / 9.0) ** 2) * trunk
    belly = np.exp(-((y - 107) / 8.0) ** 2) * trunk
    out = np.c_[0.25 * chest * V[:, 0] / 15, 0.35 * chest, front * (1.1 * chest + 0.7 * belly)]
    return out * smooth(153, 146, y)[:, None]
