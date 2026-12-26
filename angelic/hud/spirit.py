"""How Angelic's figure looks: a calm, winged being of white, see-through star dust that floats, with a light in the chest that is the orb.

Only drawing, no windows (that is body.py). The pose comes from the rig in pixel.py (where hips, hands and head are, how far he turns, how
open eyes and mouth are). He is drawn in two parts: soft shapes of light (feathers, robe, arms, face), which make him readable, and some
3,000 grains of dust that each belong to a place on him, drift a little and twinkle. Shades and dust take the colour of what he is doing.
Turning into the orb, the shapes fade and the same grains gather into it.
Everything is painted straight into blue, green, red, alpha, already multiplied by the alpha: a colour here is what `_ink` makes of it.
"""
from __future__ import annotations

import math

import cv2
import numpy as np

from .. import festive
from . import dances
from .pixel import CX, FLOOR, FORE, ORB_Y, UPPER, H, W, joint

# What he is doing, as a colour (red, green, blue). The orb uses the same ones (web/dot.js).
TINTS = {"": (150, 205, 255), "listen": (64, 150, 255), "think": (170, 120, 255), "type": (70, 225, 150), "talk": (40, 220, 235),
         "sing": (255, 120, 200), "ask": (255, 178, 60), "error": (255, 90, 90), "sleep": (105, 120, 200),
         "guard": (255, 96, 40), "scared": (235, 232, 150), "care": (120, 235, 190), "calm": (190, 170, 255)}
TINTS.update({"dance " + k: v for k, v in dances.TINTS.items()})
# What a move looks like in light, beside him
FX = {"guard": "shield", "fight": "bolts", "spin": "swirl", "loop": "trail", "magic": "burst", "celebrate": "burst", "meditate": "aura", "sweep": "sweep", "inspect": "lens",
      "sway": "notes", "clap": "burst", "flex": "aura", "dance": "dance"}
HOVER = 5.0                   # cells between him and the floor
WHITE, NIGHT = (255, 255, 255), (30, 40, 90)   # his light, and what his shades are deepened with

_r = np.random.default_rng(11)


def _u(n):
    return _r.random(n).astype(np.float32)


def _disc(n):
    a, r = _u(n) * 2 * np.pi, np.sqrt(_u(n))
    return np.cos(a) * r, np.sin(a) * r


def _mix(a, b, k: float) -> tuple:
    return tuple(x + (y - x) * k for x, y in zip(a, b, strict=True))


def _plain(p: dict) -> dict:
    """The pose in ordinary numbers: one of numpy's own among them would make all sums below twice as slow."""
    return {k: float(v) for k, v in p.items()}


def _ink(colour, alpha: float = 1.0) -> tuple:
    """Red, green, blue and how solid: as the picture stores it."""
    r, g, b = colour
    return int(b * alpha), int(g * alpha), int(r * alpha), int(255 * alpha + 0.999)


# ── his measures: tables he is cut from (cells) ──
ROWS = (  # feathers: how many, from where to where along the wing's bone, how long, how wide, how much tint, how solid
    (10, 0.10, 1.00, 1.00, 2.6, 0.52, 0.52), (8, 0.08, 0.96, 0.58, 2.5, 0.24, 0.64), (5, 0.10, 0.88, 0.32, 2.7, 0.08, 0.80))
_FT = np.array([0, 0.25, 0.55, 0.80, 0.94, 1.0, 0.94, 0.80, 0.55, 0.25], np.float32)          # one feather: along it, and to the side
_FN = np.array([-0.45, -0.85, -1.0, -0.82, -0.45, 0, 0.45, 0.82, 1.0, 0.85], np.float32)
_FU = np.concatenate([np.linspace(a, b, n) for n, a, b, *_ in ROWS]).astype(np.float32)
_FL, _FW = (np.concatenate([np.full(r[0], r[i], np.float32) for r in ROWS]) for i in (3, 4))
_FSIDE = _FW[:, None] * _FN * (0.85 + 0.15 * _FL[:, None])
_FROW = np.concatenate([np.full(r[0], i) for i, r in enumerate(ROWS)])
_TV = np.array([-0.07, -0.02, 0.05, 0.13, 0.30, 0.52, 0.72, 0.88, 1.0], np.float32)          # torso: neck, shoulders, waist, hips
_TH = np.array([2.3, 4.0, 7.0, 7.7, 6.8, 5.5, 4.7, 5.0, 5.6], np.float32)
_SV = np.linspace(0, 1, 11, dtype=np.float32)                                                # the skirt of the robe, from hips to hem
_FACE = np.linspace(0, 2 * np.pi, 26, endpoint=False)
_FACE = np.cos(_FACE) * (6.7 - 1.6 * np.clip(np.sin(_FACE), 0, 1) ** 2.2) + 1j * np.sin(_FACE) * np.where(np.sin(_FACE) > 0, 7.3, 7.0)
_JAW, _NOSE = np.clip(_FACE.imag / 7, 0, 1), np.array([-0.35 + 2.75j, 0.1 + 3.05j, 0.5 + 2.8j])
CURLS = np.array([(-6.1, -1.6, 1.5), (6.1, -1.6, 1.5), (-6.0, -4.0, 2.1), (6.0, -4.0, 2.1), (-4.3, -6.4, 2.4), (4.5, -6.3, 2.4), (-1.6, -7.9, 2.6), (1.9, -7.8, 2.6), (0.2, -6.4, 3.0)], np.float32)
FRINGE = np.array([(-5.4, -3.9, 1.5), (-3.5, -5.2, 1.8), (-1.0, -5.9, 1.9), (1.7, -5.8, 1.9), (4.0, -4.9, 1.7), (5.6, -3.7, 1.4)], np.float32)
_LOCKS = np.concatenate([CURLS, FRINGE])
_EU = np.linspace(-1, 1, 11)                                                                 # across an eye
_ARC = np.sqrt(1 - _EU ** 2)
_SOFT = {}                                                                                   # the spots _blob has made
_MU = np.linspace(-1, 1, 11)                                                                 # across the mouth
_MARC = (1 - _MU ** 2) ** 0.42
_FOLD = 0.03 + 0.10 * _SV
_ORBITS = ((1.38, 0.30, -0.46), (1.84, 0.24, -0.20))                                         # the orb's rings: how wide, how round they look, where they lean
# The halo is an atom over his head: three rings, each with an electron, that turn round a small nucleus the way planets go round a sun
_ATOM = tuple((i * 2 * math.pi / 3, r, speed) for i, (r, speed) in enumerate(((9.2, 2.3), (8.4, -2.9), (8.8, 1.8))))      # where it leans first, how wide, how fast its electron goes
_HEART = np.array([x + 1j * y for x, y in ((0, 1.1), (-0.95, 0.1), (-1.0, -0.45), (-0.55, -0.85), (0, -0.4), (0.55, -0.85), (1.0, -0.45), (0.95, 0.1))])
_LEAN, _SEEN = 0.42, 0.16                                                                     # how steep the rings are; how far we look down on them
_RA = np.linspace(0, 2 * np.pi, 40, endpoint=False)


def ring(i: int, a, t: float):
    """Points at the angles `a` of ring `i` at the moment t, in cells from the nucleus: (x + yj, how near: 1 in front, -1 behind)."""
    first, r, _ = _ATOM[i]
    turn = first + t * 0.55                                              # the ring itself goes round too, like a coin that is about to fall
    x, y, z = np.cos(a), np.sin(a) * math.sin(_LEAN), np.sin(a) * math.cos(_LEAN)
    x, z = x * math.cos(turn) - z * math.sin(turn), x * math.sin(turn) + z * math.cos(turn)
    y, z = y * math.cos(_SEEN) + z * math.sin(_SEEN), z * math.cos(_SEEN) - y * math.sin(_SEEN)
    return (x + 1j * y) * r, z


class Spirit:
    festive = ""                  # the look of a special day (festive.LOOKS): coloured electrons, and something that falls or rises round him
    N = {"head": 330, "body": 330, "robe": 1000, "arm": 110, "wing": 560, "halo": 90, "motes": 80}

    def __init__(self):
        n = self.N
        self.head, self.hair = _disc(n["head"]), (_u(n["head"]) * len(_LOCKS)).astype(int)
        self.skin = np.arange(n["head"]) < 40                                # a few grains on the face, the rest in his hair
        self.body = _u(n["body"]) * 2 - 1, _u(n["body"])
        self.robe = _u(n["robe"]) * 2 - 1, _u(n["robe"]) ** 0.75
        self.arms = [(_u(n["arm"]), _u(n["arm"]) * 2 - 1) for _ in range(2)]
        self.wings = [((_u(n["wing"]) * len(_FU)).astype(int), _u(n["wing"]) ** 0.55, _u(n["wing"]) * 2 - 1) for _ in range(2)]
        self.quills = [_FW[f] * s * np.sin(np.pi * np.clip(0.12 + 0.8 * v, 0, 1)) * 0.95 for f, v, s in self.wings]
        self.halo = np.linspace(0, 2 * np.pi, n["halo"], endpoint=False, dtype=np.float32)
        self.motes = _u(n["motes"]), _u(n["motes"]), _u(n["motes"])
        total = n["head"] + n["body"] + n["robe"] + 2 * n["arm"] + 2 * n["wing"] + n["halo"] + n["motes"]
        self.phase, self.pace, self.size = _u(total) * 6.283, 0.6 + _u(total) * 1.6, _u(total)
        self.big = np.nonzero(self.size > 0.86)[0]
        self._still()
        self.total = total
        self._orbit()

    def _orbit(self):
        """Where the grains gather when he is the orb (as web/dot.js draws it): two arms of a galaxy in a globe, some on the rings round it."""
        k = np.arange(self.total)
        far, ring = np.sqrt((k * 0.618034) % 1), k % 5 == 4
        a = 2.7 * np.log(far + 0.10) + np.pi * (k % 2) + (self.size - 0.5) * 1.5 + 2.2 * (self.phase / 6.283 - 0.5) ** 3
        lane = np.where(ring, 1 + k // 5 % 2, 0)                                # 0 in the globe, 1 and 2 on a ring
        wide, flat, lean = np.array([(0.93, 0.72, -0.42), *_ORBITS]).T[:, lane]
        far, a = np.where(ring, 1.0, far) * wide, np.where(ring, self.phase, a)
        self.orb = a.astype(np.float32), np.array([-0.9, 0.7, -0.5], np.float32)[lane], *((far * m).astype(np.float32) for m in (np.cos(lean), flat * np.sin(lean), np.sin(lean), flat * np.cos(lean)))
        self.glint = np.where(ring, 0.13, (k % 3 == 0) * (0.09 + 0.40 * np.exp(-9 * far) + 0.6 * (self.size > 0.90))).astype(np.float32)      # (so many on so few pixels: a third is enough)

    def _gather(self, t: float, radius: float):
        """(x, y) of every grain while he is the orb: the galaxy turns, the rings run the other way."""
        a, pace, xc, xs, yc, ys = self.orb
        a = a + pace * float(t)
        c, s = np.cos(a) * radius, np.sin(a) * radius
        return CX + c * xc - s * xs, ORB_Y + c * yc + s * ys

    def _globe(self, out, px: int, tint, r: float, much: float):
        """The orb itself, under its grains: dark glass with a rim of light, and the rings, which pass behind it and in front."""
        x0, y0, x1, y1 = self._box(px, CX - r * 2.1, ORB_Y - r * 2.1, CX + r * 2.1, ORB_Y + r * 2.1)
        lay, o = np.zeros((y1 - y0, x1 - x0, 4), np.uint8), complex(CX - x0 / px, ORB_Y - y0 / px)
        half = np.exp(1j * np.linspace(0, np.pi, 17))
        rings = [((half.real * w + 1j * half.imag * w * k) * r * complex(math.cos(a), math.sin(a)), _ink(_mix(tint, NIGHT, 0.15 + 0.2 * i), 0.9)) for i, (w, k, a) in enumerate(_ORBITS)]
        for z, ink in rings:
            cv2.polylines(lay, [self._pts(o - z, px)], False, ink, 1, cv2.LINE_AA, 4)
        self._ball(lay, px, o, r, _ink(_mix(tint, WHITE, 0.25)))
        self._ball(lay, px, o, r - 0.9 / px, _ink(_mix(tint, (6, 10, 26), 0.72)))
        self._ball(lay, px, o, r - 2.2 / px, _ink(_mix(tint, (4, 7, 18), 0.93)))
        shine = o + 0.84 * r * np.exp(1j * np.linspace(-2.9, -1.8, 7))
        cv2.polylines(lay, [self._pts(shine, px)], False, _ink(WHITE, 0.8), 1, cv2.LINE_AA, 4)
        for z, ink in rings:
            cv2.polylines(lay, [self._pts(o + z, px)], False, ink, 1, cv2.LINE_AA, 4)
        b, lay = out[y0:y1, x0:x1], lay.astype(np.float32) * much
        b[:] = b * (1 - lay[..., 3:] * np.float32(1 / 255)) + lay

    def _still(self):
        """What never changes about the grains: how bright they are, how much they are tinted, how far they drift."""
        n, v, (bs, bv), uy = self.N, self.robe[1], self.body, self.head[1]
        self.skirt, self.hem = 6.6 * v ** 1.35, v ** 1.3 * v
        self.waist = bs * np.interp(bv, _TV, _TH).astype(np.float32) * 0.94
        self.sleeves = [(np.minimum(u * 2, 1), np.maximum(u * 2 - 1, 0), side * (1.8 + 1.2 * np.maximum(u * 2 - 1, 0))) for u, side in self.arms]
        lights, tints = [], []
        for f, q, side in self.wings:
            lights.append(0.25 + 0.75 * q * (np.abs(side) < 0.45))
            tints.append(0.25 + 0.6 * q)
        lights += [(0.25 + 0.75 * np.minimum(v * 1.6, 1)) * (1.05 - v) ** 0.45, 0.30 + 0.5 * np.abs(bs)]
        tints += [0.10 + 0.75 * v, 0.10 + 0.5 * np.abs(bs)]
        for _, side in self.arms:
            lights.append(0.30 + 0.5 * np.abs(side))
            tints.append(0.15 + 0.5 * np.abs(side))
        lights += [np.where(self.skin, 0.25, 0.35 + 0.65 * (uy < 0.1)), np.zeros(n["halo"] + n["motes"])]      # (these two change)
        tints += [np.where(self.skin, 0.1, 0.25), np.full(n["halo"], 0.35), np.full(n["motes"], 0.8)]
        self.light, self.tone = np.concatenate(lights).astype(np.float32), np.concatenate(tints).astype(np.float32)
        self.drift, self.quick, self.late = 0.18 + 0.45 * self.tone, self.phase * 1.7, self.phase * 3

    # ── where every grain is ──
    def place(self, p: dict, t: float, spread: float = 0.62, wind: float = 0.0, flow: float = 0.0):
        """(x, y, light, how much of the tint) of every grain, in cells; and where the parts of him are, for the shapes.
        `flow`: how fast he goes sideways (-1 to 1). What hangs loose stays behind it, the more the farther it is from him."""
        p, t, spread, wind, flow = _plain(p), float(t), float(spread), float(wind), max(-1.3, min(1.3, float(flow)))
        yaw, turn = p["yaw"], abs(p["yaw"])
        low = max(0.0, min(1.0, (p["hip"] - 5) / 20.5))                       # 1 upright, 0 sitting on the floor
        bob = math.sin(t * 1.15) * 1.5 * (0.35 + 0.65 * low)
        bx, by = CX + p["x"], FLOOR - p["air"] - HOVER * (0.3 + 0.7 * low) - bob
        hx, hy = bx, by - p["hip"]
        up = 19.5 + p["breath"] * 0.8
        sx, sy = hx + math.sin(p["lean"]) * up, hy - math.cos(p["lean"]) * up
        at = {"s": (sx, sy), "h": (hx, hy), "low": low, "foot": bx, "chest": ((sx * 0.72 + hx * 0.28) + yaw * 2.2, sy * 0.72 + hy * 0.28)}
        X, Y = [], []

        def add(x, y):
            X.append(x)
            Y.append(y)

        # wings, behind him: feathers in three rows along a raised bone; the beat runs from the shoulder out to the tip
        u, wings = _FU, []
        beat = np.sin(t * 1.15 - 0.7 - 1.1 * u) + 0.25 * np.sin(t * 2.3 - 2.0 * u)
        for i, side in enumerate((-1, 1)):
            open_ = (0.42 + 0.60 * spread) * (1 - 0.42 * turn if side * yaw >= 0 else 1 - 0.12 * turn)
            q = 1 - u
            x = side * (2.5 + (2 * q * u * 10 + u * u * 21) * open_) - flow * 3.0 * u
            y = 4.5 + 2 * q * u * (-11 - 16 * spread) + u * u * (-3 - 13 * spread) - beat * 1.5 * u + abs(flow) * 1.5 * u
            a = 0.10 + (0.25 + 0.80 * spread) * u ** 1.25 + beat * 0.07 * u - side * flow * 0.32 * (0.4 + u)
            long = (14 + 12.5 * np.sin(np.pi * (0.10 + 0.66 * u))) * _FL
            dx, dy = side * np.sin(a) * (0.55 + 0.45 * open_), np.cos(a)
            wings.append((sx + x, sy + y, dx, dy, long, side))
            f, v, _ = self.wings[i]
            w = self.quills[i]
            add(sx + x[f] + dx[f] * long[f] * v - dy[f] * w, sy + y[f] + dy[f] * long[f] * v + dx[f] * w)
        at["wings"] = wings

        # the robe: no legs, it thins out into dust
        long = max(9.0, p["hip"] + 1)

        def skirt(v, flare, hem):
            half = (5.6 + flare + 6.5 * (1 - low) * v) * (1 - 0.25 * turn)
            return half, hx + np.sin(t * 1.5 - v * 3.0) * 1.3 * v - (wind * 6 * v * v + flow * 8.5 * hem), hy - 0.5 + v * long - abs(flow) * 2.0 * v * v
        s, v = self.robe
        half, mid, y = skirt(v, self.skirt, self.hem)
        add(mid + s * half, y + np.sin(s * 5 + t) * 1.2 * v)
        at["skirt"] = skirt(_SV, 6.6 * _SV ** 1.35, _SV ** 2.3)

        # the body
        v = self.body[1]
        add(sx + (hx - sx) * v + self.waist * (1 - 0.28 * turn), sy + (hy - sy) * v)

        # arms in wide sleeves
        lift, wide, arms = p["lift"] * 2.2, 7.0 * (1 - 0.55 * turn), []
        for i, side in enumerate((-1, 1)):
            n = "lr"[i]
            jx, jy = sx + side * wide, sy + 2.4 - lift
            tx, ty = jx + p[n + "x"], jy + p[n + "y"]
            if i and p.get("mic", 0.0) > 0:                                  # a microphone is held at chest height, a little to the side
                tx, ty = tx + 2.2 * p["mic"], ty + 3.6 * p["mic"]
            beside, level = side * (tx - sx - yaw * 1.6), abs(ty - sy + 8)        # a hand at his ear or temple stays beside the face
            if 4.0 < beside < 11 and level < 6:
                tx += side * 2.6 * min(1.0, (beside - 4) / 2, (11 - beside) / 2) * min(1.0, (6 - level) / 2)
            ex, ey, wx, wy = joint(jx, jy, tx, ty, UPPER, FORE, p[n + "b"])
            arms.append((jx, jy, ex, ey, wx, wy))
            a, b, r = self.sleeves[i]
            d = math.hypot(wx - jx, wy - jy) or 1
            add(jx + (ex - jx) * a + (wx - ex) * b - (wy - jy) / d * r, jy + (ey - jy) * a + (wy - ey) * b + (wx - jx) / d * r)
        at["arms"], at["hands"] = arms, [a[4:] for a in arms]

        # the head: a few grains on the face, most of them in the curls, which nod after him
        c, s = math.cos(p["head"]), math.sin(p["head"])
        fx, fy = sx + yaw * 1.6 + s * 6.0, sy - 9.8 + p["nod"] * 1.8
        locks = _LOCKS.copy()
        loose = np.clip(-locks[:, 1] - 1.5, 0, 9) / 6
        locks[:, 0] += -yaw * np.where(np.arange(len(locks)) < len(CURLS), 1.5, -0.8) - (flow * 1.8 - np.sin(t * 1.7 + locks[:, 0] * 0.5) * 0.18) * loose
        locks[:, 1] += p["nod"] * 0.5 + np.sin(t * 1.3 + locks[:, 0]) * 0.12
        at["head"], at["face"], at["locks"] = (c, s), (fx, fy), locks
        ux, uy = self.head
        x = np.where(self.skin, ux * 5.0, locks[self.hair, 0] + ux * locks[self.hair, 2] * 1.05)
        y = np.where(self.skin, uy * 5.8, locks[self.hair, 1] + uy * locks[self.hair, 2] * 1.05)
        add(fx + x * c - y * s, fy + x * s + y * c)

        # the halo: grains follow the electrons round their rings; motes rise around him
        ox, oy = fx + s * 13.4 - flow * 2.2, fy - 13.4 * c + math.sin(t * 1.15 - 0.5) * 0.4
        at["halo"] = ox, oy
        third, dots, glow = len(self.halo) // 3, [], []
        for i, (_, _, speed) in enumerate(_ATOM):
            behind = self.halo[:third] * 3                                # 0 at the electron, a full round behind it
            z, near = ring(i, t * speed - math.copysign(1, speed) * behind, t)
            dots.append(z)
            glow.append(np.exp(-behind * 0.55) * (0.75 + 0.25 * near))
        dots, a, halo = np.concatenate(dots), self.halo, np.concatenate(glow)
        add(ox + dots.real, oy + dots.imag)
        a, b, c = self.motes
        rise = (b + t * (0.02 + 0.045 * c)) % 1
        add(bx + (a - 0.5) * 58 + np.sin(t * 0.8 + c * 6) * 2.5 - wind * 6 - flow * 5, by - rise * 66)

        light = self.light.copy()
        light[-len(halo) - len(a):-len(a)], light[-len(a):] = halo, np.sin(np.pi * rise) * (0.35 + 0.65 * c)
        x = np.concatenate(X, dtype=np.float32) + np.sin(t * self.pace + self.phase) * self.drift
        y = np.concatenate(Y, dtype=np.float32) + np.cos(t * 0.8 * self.pace + self.quick) * self.drift
        return x, y, light * (0.72 + 0.38 * np.sin(t * 1.9 * self.pace + self.late)), self.tone, at

    # ── light ──
    def _lay(self, x, y, light, k, px: int, tint, body: float = 1.0, globe: tuple = (0.0, 0.0)) -> np.ndarray:
        """Grains to a picture: float layers (blue, green, red, alpha), multiplied by the alpha.
        `body`: how solid the light between them is; `globe`: the orb under them (its size, how much of it)."""
        w, h = W * px, H * px
        xi, yi = (x * px).astype(np.int32), (y * px).astype(np.int32)
        big = self.size > 0.80
        if big.any():                                                        # one grain in five is a bigger one
            xi, yi = np.concatenate([xi, xi[big] + 1, xi[big], xi[big] + 1]), np.concatenate([yi, yi[big], yi[big] + 1, yi[big] + 1])
            light, k = np.concatenate([light, *[light[big] * 0.7] * 3]), np.concatenate([k, *[k[big]] * 3])
        ok = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h) & (light > 0.02)
        at = yi[ok] * w + xi[ok]
        dust = np.bincount(at, light[ok], w * h).reshape(h, w).astype(np.float32)
        hue = np.bincount(at, light[ok] * k[ok], w * h).reshape(h, w).astype(np.float32)
        small = cv2.resize(cv2.merge([dust, hue]), (w // 2, h // 2), interpolation=cv2.INTER_AREA)
        both = cv2.GaussianBlur(small, (0, 0), 0.62 * px)                     # the see-through body between the grains
        glow = cv2.resize(cv2.GaussianBlur(cv2.resize(small[..., 0], (w // 8, h // 8), interpolation=cv2.INTER_AREA), (0, 0), 0.8 * px), (w // 2, h // 2))
        soft = both[..., 0]
        part = np.clip(both[..., 1] / (soft + 1e-4), 0, 1)
        halo = 0.34 * np.clip(glow * 2.2, 0, 1)
        edge = 0.60 * np.clip(soft * 2.6, 0, 1)                               # a shade of the colour under the white: he reads on a white page too
        fill = 0.62 * np.clip(soft * 1.5 - 0.06, 0, 1) * body
        k1, k2 = (1 - edge) * (1 - fill), 1 - fill
        under = [halo * k1 * c + edge * k2 * c * 0.36 + fill * (255 * (1 - 0.6 * part) + c * 0.6 * part) for c in map(float, tint[::-1])]
        under.append(255 * (1 - (1 - halo) * k1))
        out = cv2.resize(cv2.merge([a.astype(np.float32) for a in under]), (w, h), interpolation=cv2.INTER_LINEAR)
        if globe[1] > 0.02:
            self._globe(out, px, tint, *globe)
        ys, xs = np.nonzero(dust > 0.02)                                      # the grains themselves, sharp
        a = np.minimum(dust[ys, xs] * 0.95, 1)[:, None]
        q = (0.5 * np.minimum(hue[ys, xs] / dust[ys, xs], 1))[:, None]
        colour = np.empty((len(ys), 4), np.float32)
        colour[:, :3] = 255 * (1 - q) + np.array(tint[::-1], np.float32) * q
        colour[:, 3] = 255
        out[ys, xs] = out[ys, xs] * (1 - a) + colour * a
        return out

    @staticmethod
    def _blob(out, px, x, y, rx, ry, colour, alpha, soft=0.6):
        """A soft ellipse; colour is red, green, blue."""
        x, y, rx, ry = x * px, y * px, max(0.3, rx * px), max(0.3, ry * px)
        x0, x1 = max(0, int(x - rx * (1 + soft) - 1)), min(out.shape[1], int(x + rx * (1 + soft) + 2))
        y0, y1 = max(0, int(y - ry * (1 + soft) - 1)), min(out.shape[0], int(y + ry * (1 + soft) + 2))
        if x0 >= x1 or y0 >= y1:
            return
        if soft not in _SOFT:                                                 # one round spot for each softness, stretched to every size
            q = (np.arange(64, dtype=np.float32) - 31.5) / 31.5 * (1 + soft)
            _SOFT[soft] = np.clip((1 + soft - np.sqrt(q * q + (q * q)[:, None])) * (0.5 / soft), 0, 1).astype(np.float32)
        kx, ky = 31.5 / (1 + soft) / rx, 31.5 / (1 + soft) / ry
        a = cv2.warpAffine(_SOFT[soft], np.array([[kx, 0, (x0 + 0.5 - x) * kx + 31.5], [0, ky, (y0 + 0.5 - y) * ky + 31.5]]), (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP) * float(alpha)
        b = out[y0:y1, x0:x1]
        top = np.empty_like(b)
        top[:] = _ink(colour)
        b[:] = cv2.blendLinear(b, top, 1 - a, a)

    # Points are complex numbers here (x + yj, in cells): turning, shifting and "a quarter turn to the side" are then one sum each.
    @staticmethod
    def _pts(z, px):
        z = np.asarray(z, np.complex128) * (16 * px) - (8 + 8j)
        return np.rint(z.view(np.float64)).astype(np.int32).reshape(-1, 2)

    @classmethod
    def _shape(cls, out, px, z, ink, line=None):
        """A filled shape with smooth edges; and its outline."""
        q = [cls._pts(z, px)]
        cv2.fillPoly(out, q, ink, cv2.LINE_AA, 4)
        if line:
            cv2.polylines(out, q, True, line, 1, cv2.LINE_AA, 4)

    @classmethod
    def _line(cls, out, px, z, ink, wide: float = 0.4):
        """A stroke `wide` cells thick, cut as a shape: cv2's own lines only come in whole pixels."""
        z = z.tolist() if isinstance(z, np.ndarray) else z                     # (so few points: plain Python beats numpy)
        n, half, one, two = len(z) - 1, max(0.12, wide / 2 - 0.5 / px), [], []   # (smooth edges add half a pixel all round)
        for i, q in enumerate(z):
            d = z[min(i + 1, n)] - z[max(i - 1, 0)]
            d *= half / (abs(d) or 1)
            q = q - d * 0.8 if i == 0 else q + d * 0.8 if i == n else q
            one.append(q - d * 1j)
            two.append(q + d * 1j)
        cv2.fillPoly(out, [cls._pts(one + two[::-1], px)], ink, cv2.LINE_AA, 4)

    @staticmethod
    def _ball(out, px, z, r: float, ink):
        cv2.circle(out, (round((z.real * px - 0.5) * 16), round((z.imag * px - 0.5) * 16)), round(r * px * 16), ink, -1, cv2.LINE_AA, 4)

    @staticmethod
    def _stick(out, px, a, b, wide: float, ink):
        """A short straight piece with round ends; quick, but only in whole pixels."""
        a, b = ((round((z.real * px - 0.5) * 16), round((z.imag * px - 0.5) * 16)) for z in (a, b))
        cv2.line(out, a, b, ink, max(1, round(wide * px)), cv2.LINE_AA, 4)

    @staticmethod
    def _over(out, top, box):
        """A piece of a picture over another one, at a box (x0, y0, x1, y1)."""
        x0, y0, x1, y1 = box
        if x1 > x0 and y1 > y0:
            b, inv = out[y0:y1, x0:x1], cv2.bitwise_not(top[..., 3])
            b[:] = cv2.add(cv2.multiply(b, cv2.merge([inv] * 4), scale=1 / 255), top)

    @staticmethod
    def _box(px, x0, y0, x1, y1) -> tuple:
        return max(0, int(x0 * px)), max(0, int(y0 * px)), max(0, min(W * px, int(x1 * px) + 1)), max(0, min(H * px, int(y1 * px) + 1))

    @staticmethod
    def _rim(part, px, colour, much: float, wide: float = 1.0, rows=0.0):
        """Shade the edges with a colour: that makes it round, and lets white stand out on white. `rows`: so much more in every row."""
        if not part.size:
            return part
        a = part[..., 3]
        near = 2 * round(1.5 * wide * px) + 1
        k = cv2.subtract(a, cv2.blur(a, (near, near), borderType=cv2.BORDER_CONSTANT)).astype(np.float32) * (much / 120)
        k = np.minimum(k + rows, much).astype(np.float32)
        shade = cv2.merge([*(cv2.convertScaleAbs(a, alpha=c / 255) for c in colour[::-1]), a])
        return cv2.blendLinear(part, shade, 1 - k, k)

    # ── his parts, from the back to the front ──
    def _wings(self, out, at, px, tint):
        fills = [_ink(_mix(WHITE, tint, r[5]), r[6]) for r in ROWS]
        edge = [_ink(_mix(_mix(tint, WHITE, 0.10 + 0.22 * i), NIGHT, 0.20), 0.62 + 0.1 * i) for i in range(3)]
        aa, n = cv2.LINE_AA, ROWS[0][0]
        for x, y, dx, dy, long, side in at["wings"]:
            z, d = x + 1j * y, dx + 1j * dy
            q = z[:, None] + d[:, None] * (long[:, None] * (_FT - side * 0.10j * _FT ** 2) + 1j * _FSIDE)      # feathers curve towards the body
            q = np.rint(((q * px - (0.5 + 0.5j)) * 16).astype(np.complex128).view(np.float64)).astype(np.int32).reshape(len(z), -1, 2)
            for f, r in zip(q, _FROW, strict=True):
                f = [f]
                cv2.fillPoly(out, f, fills[r], aa, 4)
                cv2.polylines(out, f, True, edge[r], 1, aa, 4)
            self._line(out, px, z[:n] + 0.4j, _ink(_mix(WHITE, tint, 0.10), 0.92), 2.2)      # the bone

    def _robe(self, out, p, at, px, tint, t):
        (sx, sy), (hx, hy), yaw, slim = at["s"], at["h"], p["yaw"], 1 - 0.28 * abs(p["yaw"])
        half, mid, y = at["skirt"]
        s, h, z = complex(sx, sy), complex(hx, hy), mid + 1j * y
        c, th = s + (h - s) * _TV, _TH * slim
        left, right = np.concatenate([c - th, (z - half)[1:]]), np.concatenate([c + th, (z + half)[1:]])
        lay, dark = np.zeros_like(out), _ink(_mix(tint, NIGHT, 0.30), 0.90)
        self._shape(lay, px, np.concatenate([left, right[::-1]]), _ink(_mix(WHITE, tint, 0.05), 0.82))
        shade = _ink(_mix(WHITE, tint, 0.48), 0.78)
        for i, at_ in enumerate((-0.80, -0.38, 0.06, 0.48, 0.86)):             # folds that open towards the hem
            w = _FOLD * (1 + 0.5 * np.sin(t * 0.9 + i * 2.1 + _SV * 2))
            m = z + half * (at_ + yaw * 0.18)
            self._shape(lay, px, np.concatenate([m - half * w, (m + half * w)[::-1]]), shade)
        cloth = _ink(tint, 0.95)                                              # the sash, and its end that hangs down and trails
        a, b, w, w2 = h + (s - h) * 0.31, h + (s - h) * 0.17, 5.05 * slim, 5.2 * slim
        self._shape(lay, px, [a - w, a + w * 0.2 + 0.6j, a + w, b + w2, b + w2 * 0.2 + 0.7j, b - w2], cloth, dark)
        v = _SV[:8]
        r = hx + 2.6 + 1.5 * yaw + (mid[:8] - hx) * 1.25 + v * 1.5 + 1j * (y[:8] - 2.2)
        self._shape(lay, px, np.concatenate([r - 0.8 - v * 0.5, (r + 0.8 + v * (0.7 + 1.2j))[::-1]]), cloth, dark)
        c = complex(*at["chest"])                                             # the collar runs down to the light in his chest
        for side in (-1, 1):
            a = s + side * 2.6 * (1 - 0.3 * abs(yaw)) + yaw - 1.6j
            self._shape(lay, px, [a - side * 0.6 - 0.2j, a + side * 1.7 + 0.9j, c + side * 1.0 - 0.6j, c - side * 0.3 - 1.2j], cloth, dark)
        x0, y0, x1, y1 = box = self._box(px, min(left.real.min(), r.real.min()) - 2, sy - 3, max(right.real.max(), r.real.max()) + 3, y[-1] + 2)
        if x1 <= x0 or y1 <= y0:
            return
        v = np.clip(((np.arange(y0, y1, dtype=np.float32) + 0.5) / px - y[0]) / max(1.0, y[-1] - y[0]), 0, 1)[:, None]
        part, fade = self._rim(lay[y0:y1, x0:x1], px, _mix(tint, NIGHT, 0.18), 0.9, rows=0.5 * v), np.empty((y1 - y0, x1 - x0, 4), np.uint8)
        fade[:] = (np.minimum(1.12 - v, 1) ** 1.25 * 255)[..., None]           # downwards it takes more of his colour, and thins out
        self._over(out, cv2.multiply(part, fade, scale=1 / 255), box)

    def _halo(self, out, at, px, tint, front: bool, t: float):
        """The atom over his head: what is behind the nucleus is drawn before his head, the rest after it."""
        o, side = complex(*at["halo"]), 1 if front else -1
        if front:                                                         # the nucleus: a few grains of light that turn round each other
            self._blob(out, px, o.real, o.imag, 3.0, 3.0, tint, 0.7, 0.9)
            for k in sorted(range(3), key=lambda k: math.sin(t * 1.4 + k * 2.09)):
                b = t * 1.4 + k * 2.09
                self._ball(out, px, o + 0.85 * math.cos(b) + 0.5j * math.sin(b + 0.6), 1.55, _ink(_mix(tint, NIGHT, 0.10)))
                self._ball(out, px, o + 0.85 * math.cos(b) - 0.2 + 1j * (0.5 * math.sin(b + 0.6) - 0.2), 1.15, _ink(_mix(WHITE, tint, 0.12 + 0.12 * k)))
        for i, (_, _, speed) in enumerate(_ATOM):
            z, near = ring(i, _RA, t)
            here = near * side > -0.04
            if here.any() and not here.all():
                q = np.roll(z, -int(np.flatnonzero(here & ~np.roll(here, 1))[0]))[:int(here.sum())]      # this half, from one end to the other
                self._line(out, px, o + q, _ink(_mix(tint, NIGHT, 0.12), 0.60 if front else 0.40), 0.75)
                self._line(out, px, o + q, _ink(_mix(WHITE, tint, 0.30), 0.95 if front else 0.60), 0.32)
            a = t * speed
            tint = festive.LOOKS[self.festive][1][i] if self.festive else tint
            z, near = ring(i, np.array([a]), t)
            if near[0] * side > 0 or front and near[0] == 0:
                e, big = o + complex(z[0]), 0.95 + 0.30 * float(near[0])      # an electron is bigger when it is on our side
                self._blob(out, px, e.real, e.imag, big * 1.7, big * 1.7, tint, 0.6, 0.8)
                self._ball(out, px, e, big, _ink(_mix(tint, NIGHT, 0.12)))
                self._ball(out, px, e, big * 0.7, _ink(WHITE))

    def _feast(self, out, at: dict, px: int, t: float):
        """What a special day lets fall round him: snow, petals, confetti; hearts and sparks go up."""
        cx, cy = at["chest"]
        r, q, up = self.phase, self.size, self.festive in ("love", "newyear", "eid")
        for i, colour in enumerate(festive.LOOKS[self.festive][1]):
            at_ = slice(i * 14, i * 14 + 14)
            a, b, c = r[at_] / 6.283, q[at_], self.pace[at_]
            k = (b + t * (0.035 + 0.035 * c)) % 1
            x, y = cx + (a - 0.5) * 62 + np.sin(t * (0.5 + b) + a * 20) * 2.2, cy + ((0.5 - k) if up else (k - 0.5)) * 66
            light = np.sin(np.pi * k) * (0.45 + 0.55 * b)
            if self.festive == "love":
                for u, v, w, p in zip(x[:5].tolist(), y[:5].tolist(), light[:5].tolist(), b[:5].tolist(), strict=True):
                    big, z = 0.9 + 0.9 * p, complex(u, v)
                    if w > 0.15 and 2 < u < W - 2 and 2 < v < H - 2:
                        self._shape(out, px, z + _HEART * big, _ink(colour, 0.9 * w))
                continue
            if self.festive == "christmas" and i:                            # (snow is white; a few flakes catch the lights)
                colour = (255, 255, 255) if i == 1 else colour
            self._dots(out, px, x, y, light, colour, max(2, round(px * 0.8)))

    def _face(self, out, p: dict, at: dict, px: int, tint, t: float):
        o, turned, yaw, turn = complex(*at["face"]), complex(*at["head"]), p["yaw"], abs(p["yaw"])
        deep, ink = _ink(_mix(tint, (18, 22, 60), 0.78)), _ink(_mix(tint, NIGHT, 0.50), 0.95)

        def put(z):                                                          # from the head's own cells to the picture's
            return o + np.asarray(z) * turned
        hair, curl = _ink(_mix(tint, WHITE, 0.12), 0.94), _ink(_mix(tint, NIGHT, 0.30), 0.94)

        def locks(which):
            for x, y, r in which.tolist():
                z = o + complex(x, y) * turned
                m, q = (round((z.real * px - 0.5) * 16), round((z.imag * px - 0.5) * 16)), round(r * px * 13)
                cv2.circle(out, m, round(r * px * 16), hair, -1, cv2.LINE_AA, 4)
                cv2.ellipse(out, m, (q, q), 0, 20, 160, curl, 1, cv2.LINE_AA, 4)
        locks(at["locks"][:len(CURLS)])
        self._shape(out, px, put(_FACE + yaw * (0.5 + 0.9 * _JAW)), _ink(_mix(WHITE, tint, 0.12), 0.98), _ink(_mix(tint, NIGHT, 0.12), 0.98))
        m, down = yaw * 2.7, p["nod"] * 0.7
        z = put(m * 0.4 + 1j * (0.6 + down * 0.5))
        self._blob(out, px, z.real, z.imag, 4.2, 4.6, WHITE, 0.9, 0.45)        # light from inside
        happy, warm = min(1.0, max(0.0, (p["smile"] - 0.55) / 0.35)), _mix((255, 130, 140), tint, 0.25)
        for side in (-1, 1):
            z = put(m + side * 4.2 * (1 - 0.25 * turn) + 1j * (3.1 + down))
            self._blob(out, px, z.real, z.imag, 1.4, 0.9, warm, 0.20 + 0.25 * happy, 0.9)
        locks(at["locks"][len(CURLS):])

        # eyes: white, a wide iris in his tint, a dark rim above; the lids meet in a curve, upwards when he smiles
        shut, b = min(1.0, max(0.0, p["lid"])), p["brow"]
        ry = 2.05 * (1 + 0.12 * max(0.0, b - 0.9))
        gx, gy = max(-1, min(1, p["ex"])) * 0.75, max(-1, min(1, p["ey"])) * 0.6
        meet = (0.75 - 1.55 * happy) * _ARC + 0.35 * happy
        top, low = -ry * _ARC, ry * 0.92 * _ARC
        top, low = top + (meet - top) * shut, low + (meet - low) * max(shut, 0.42 * happy)
        parts = ((1.0, deep, 0.0), (0.70, _ink(_mix(tint, WHITE, 0.10)), 0.45), (0.36, deep, 0.05))
        sad = max(0.0, min(1.0, -p["smile"])) * (b > 0)
        slope, raise_ = 0.75 * min(0.0, b) + 0.7 * sad, -3.0 - 0.75 * max(0.0, b)
        for side in (-1, 1):
            far = 0.45 * turn if side * yaw > 0 else 0.10 * turn
            e, rx = m + side * 2.85 * (1 - 0.20 * turn) + 1j * (0.7 + down), 1.7 * (1 - far)
            lid = put(e + _EU * rx + 1j * top)
            if shut < 0.75:
                self._shape(out, px, np.concatenate([lid, put(e + _EU * rx + 1j * low)[::-1]]), _ink(WHITE))
                for size, colour, dip in parts:
                    u = np.minimum(np.maximum(gx + _EU * 1.25 * size * (1 - far), -rx * 0.97), rx * 0.97)              # what the lids leave of it
                    q = 1.65 * size * _ARC
                    v = np.maximum(gy + dip - q, np.interp(u, _EU * rx, top))
                    w = np.minimum(gy + dip + q, np.interp(u, _EU * rx, low))
                    if (w > v).any():
                        self._shape(out, px, put(e + np.concatenate([u + 1j * v, (u + 1j * np.maximum(v, w))[::-1]])), colour)
                if shut < 0.45:
                    z = put(e + gx + 0.5 + 1j * (gy - 0.75 + 0.5 * shut))
                    self._ball(out, px, z, 0.42, _ink(WHITE))
            self._line(out, px, lid, deep, 0.62)
            u = _EU[1:-1:2]                                                    # brow: inwards and down when cross, up when worried
            self._line(out, px, put(e + u * 1.95 * (1 - far * 0.7) + 1j * (raise_ - 0.42 * (1 - u * u) + side * u * slope)), ink, 0.72)

        self._line(out, px, put(m * 1.35 + 1j * down + _NOSE), _ink(_mix(WHITE, _mix(tint, NIGHT, 0.15), 0.62)), 0.45)
        smile, open_ = max(-1.0, min(1.0, p["smile"])), min(1.0, max(0.0, p["mouth"]))
        glad = max(0.0, smile)
        r = (1.8 + 1.0 * glad) * (1 - 0.25 * turn) * (1 - 0.30 * open_ * (1 - glad))
        x, curve = m * 1.12 + _MU * r, 4.7 + down + (smile + 0.22) * 1.35 * (0.45 - _MU ** 2)
        if open_ > 0.08:
            top, low = curve - 0.9 * open_ * _MARC * (1 - 0.7 * glad), curve + (0.3 + 1.9 * open_) * _MARC
            self._shape(out, px, put(np.concatenate([x + 1j * top, (x + 1j * low)[::-1]])), _ink(_mix(_mix(tint, (18, 22, 60), 0.78), (70, 10, 40), 0.35)))
            if open_ > 0.3:                                                   # a tongue, so that it is a mouth and not a hole
                k = np.maximum(top + 0.3, low - 0.8 * open_ * _MARC)[2:-2]
                self._shape(out, px, put(np.concatenate([x[2:-2] + 1j * k, (x + 1j * np.maximum(low - 0.45, top))[2:-2][::-1]])), _ink((255, 128, 140)))
        else:
            self._line(out, px, put(x + 1j * curve), deep, 0.68)

    def _arms(self, out, p, at, px, tint):
        lay = np.zeros_like(out)
        sleeve, line, trim = _ink(_mix(WHITE, tint, 0.06), 0.90), _ink(_mix(tint, NIGHT, 0.28), 0.92), _ink(tint, 0.95)
        skin, crease = _ink(_mix(WHITE, tint, 0.05), 0.98), _ink(_mix(tint, NIGHT, 0.36), 0.96)
        for i, (jx, jy, ex, ey, wx, wy) in enumerate(at["arms"]):
            j, e, w = complex(jx, jy), complex(ex, ey), complex(wx, wy)
            a, b = (e - j) / UPPER, (w - e) / FORE
            # the hand first: the sleeve lies over its wrist. Hanging down, the fingers are together; raised, they spread
            fist = i == 1 and p.get("mic", 0.0) > 0.4
            open_ = 0.0 if fist else min(1.0, max(0.0, (jy + 8 - wy) / 9))
            side = (1 if i else -1) * (1 if b.imag > -0.3 else -1)             # the thumb is on the inner side
            h, reach = w + b * 1.2, 2.5 + 1.2 * open_
            tips = [] if fist else [h + b * n * reach * complex(math.cos(k * (0.16 + 0.42 * open_)), math.sin(k * (0.16 + 0.42 * open_))) for k, n in ((-1.5, 0.86), (-0.5, 1.0), (0.5, 1.0), (1.5, 0.86))]
            tips.append(h + side * b * (1.6 + 0.9 * open_) * 1j + b * (0.7 + 0.5 * open_))
            for ink, more in ((crease, 0.5), (skin, 0.0)):
                for q in tips:
                    self._stick(lay, px, h, q, 0.6 + more * 1.8, ink)
                self._ball(lay, px, h, 1.45 + more, ink)
            c = w - b * 0.7
            for ink, more in ((line, 0.38), (sleeve, 0.0)):                    # two rounded pieces: first their edge, then the light
                for o, end, n, r0, r1 in ((j, e, a * 1j, 2.1, 1.75), (e, c + b * more, b * 1j, 1.75, 2.6)):
                    self._shape(lay, px, [o - n * (r0 + more), o + n * (r0 + more), end + n * (r1 + more), end - n * (r1 + more)], ink)
                self._ball(lay, px, j, 2.1 + more, ink)
                self._ball(lay, px, e, 1.75 + more, ink)
            self._line(lay, px, [c + b * 2.4j, c + b * 0.5, c - b * 2.4j], trim, 1.2)
        q = [v for a in at["arms"] for v in a]
        x0, y0, x1, y1 = box = self._box(px, min(q[::2]) - 6, min(q[1::2]) - 6, max(q[::2]) + 6, max(q[1::2]) + 6)
        self._over(out, self._rim(lay[y0:y1, x0:x1], px, _mix(tint, NIGHT, 0.20), 0.75, 0.8), box)

    def _heart(self, out, at, px, tint, t: float, level: float, beat: float = 1.0):
        x, y = at["chest"]                                                   # the light in his chest: the orb
        r = (1.75 + 0.25 * math.sin(t * 2.0) + 1.6 * min(1, level)) * beat
        self._blob(out, px, x, y, r * 2.1, r * 2.1, tint, 0.45, 0.9)
        self._blob(out, px, x, y, r, r, tint, 0.95, 0.6)
        self._blob(out, px, x - 0.25 * r, y - 0.3 * r, r * 0.45, r * 0.45, WHITE, 0.95, 0.7)

    def _mic(self, out, p, at, px, tint, much: float):
        """A microphone of light in his right hand, held to the mouth."""
        _, _, ex, ey, wx, wy = at["arms"][1]
        hand = complex(wx, wy) + complex(wx - ex, wy - ey) / FORE * 1.2
        d = complex(*at["face"]) + complex(p["yaw"] * 3.0, 5.2 + p["nod"] * 0.7) * complex(*at["head"]) - hand
        n = abs(d) or 1
        d, far = d / n, max(2.2, min(5.0, n - 2.6))
        end, foot, side = hand + d * far, hand - d * 3.6, d * 1j
        lay, dark = np.zeros_like(out), _ink(_mix(tint, (24, 26, 60), 0.62))
        self._shape(lay, px, [end + side * 0.95, end - side * 0.95, foot - side * 0.55, foot + side * 0.55], dark, _ink(_mix(tint, WHITE, 0.2)))
        self._ball(lay, px, end, 2.05, dark)
        self._ball(lay, px, end, 1.5, _ink(_mix(tint, WHITE, 0.45)))
        self._ball(lay, px, end - 0.45 - 0.5j, 0.5, _ink(WHITE))
        self._line(lay, px, [end - side * 1.6 - d * 1.0, end + side * 1.6 - d * 1.0], dark, 0.8)
        self._ball(lay, px, hand, 2.0, _ink(_mix(tint, NIGHT, 0.36)))          # his fist round it
        self._ball(lay, px, hand, 1.6, _ink(_mix(WHITE, tint, 0.05)))
        for k in (-0.45, 0.45):
            self._stick(lay, px, hand + side * 1.0 + d * k, hand - side * 0.7 + d * k, 0.3, _ink(_mix(tint, WHITE, 0.25)))
        self._blob(out, px, end.real, end.imag, 3.6, 3.6, tint, 0.40 * much, 0.95)
        x0, y0, x1, y1 = box = self._box(px, min(end.real, foot.real) - 3, min(end.imag, foot.imag) - 3, max(end.real, foot.real) + 3, max(end.imag, foot.imag) + 3)
        self._over(out, cv2.convertScaleAbs(lay[y0:y1, x0:x1], alpha=much), box)

    def _figure(self, p, at, px, tint, t, level: float, beat: float = 1.0) -> np.ndarray:
        """The shapes of him, without the dust."""
        out = np.zeros((H * px, W * px, 4), np.uint8)
        self._wings(out, at, px, tint)
        self._halo(out, at, px, tint, False, t)
        s, f = complex(*at["s"]), complex(*at["face"])
        self._robe(out, p, at, px, tint, t)
        self._shape(out, px, [s - 1.9 - 0.6j, s + 1.9 - 0.6j, f + 1.7 + 5j, f - 1.7 + 5j], _ink(_mix(WHITE, tint, 0.45), 0.96))      # the neck, in his chin's shade
        self._heart(out, at, px, tint, t, level, beat)
        self._face(out, p, at, px, tint, t)
        self._halo(out, at, px, tint, True, t)
        self._arms(out, p, at, px, tint)
        if p.get("mic", 0.0) > 0.05:
            self._mic(out, p, at, px, tint, min(1.0, p["mic"]))
        return out

    def _dust(self, out, x, y, light, k, px: int, tint):
        """The grains, sharp, over the shapes."""
        h, w = out.shape[:2]
        x, y, b = (x * px).astype(np.int32), (y * px).astype(np.int32), self.big
        bx, by, bl, bk = x[b], y[b], light[b] * 0.7, k[b]                     # one in seven is a bigger one
        x, y = np.concatenate([x, bx + 1, bx, bx + 1]), np.concatenate([y, by, by + 1, by + 1])
        light, k = np.concatenate([light, bl, bl, bl]), np.concatenate([k, bk, bk, bk])
        ok = np.flatnonzero((x >= 0) & (x < w) & (y >= 0) & (y < h) & (light > 0.08))
        at, whole = y[ok] * w + x[ok], out.view(np.uint32).reshape(-1)          # (a pixel moved as one number: much quicker than as four)
        a = np.minimum(light[ok] * 0.95, 1)[:, None]
        was = whole[at].view(np.uint8).reshape(-1, 4).astype(np.float32)
        was += (255 + np.array([*(0.65 * (c - 255) for c in tint[::-1]), 0], np.float32) * k[ok][:, None] - was) * a
        whole[at] = was.astype(np.uint8).view(np.uint32).reshape(-1)

    @staticmethod
    def _glow(out, px: int, tint):
        """Soft light round him, under everything."""
        h, w = out.shape[:2]
        g = cv2.GaussianBlur(cv2.resize(out[..., 3], (w // 8, h // 8), interpolation=cv2.INTER_AREA), (0, 0), 0.32 * px)
        g = cv2.resize(cv2.merge([cv2.convertScaleAbs(g, alpha=0.30 * c / 255) for c in (*tint[::-1], 255)]), (w, h), interpolation=cv2.INTER_LINEAR)
        inv = cv2.bitwise_not(out[..., 3])
        cv2.add(out, cv2.multiply(g, cv2.merge([inv] * 4), scale=1 / 255), out)

    def _screen(self, out, p: dict, at: dict, px: int, tint, t: float):
        """What he works on: a small pane of light in front of his hands."""
        x0, y0 = (at["hands"][0][0] + at["hands"][1][0]) / 2 + p["yaw"] * 4, min(h[1] for h in at["hands"]) - 5.5
        a, b = max(0, int((x0 - 8) * px)), max(0, int((x0 + 8) * px))
        c, d = max(0, int((y0 - 4.5) * px)), max(0, int((y0 + 4.5) * px))
        pane = out[c:d, a:b]
        if not pane.size:
            return
        tint = np.array(tint[::-1], np.float32)
        al = np.full((*pane.shape[:2], 1), 0.34, np.float32)
        al[:px // 2 + 1] = al[-(px // 2 + 1):] = 0.9
        al[:, :px // 2 + 1] = al[:, -(px // 2 + 1):] = 0.9
        for i in range(3):                                                   # lines being written
            y = int((2 + i * 2.2) * px)
            al[y:y + max(1, px // 2), 2 * px:int((4 + 9 * ((t * 0.7 + i * 0.37) % 1)) * px)] = 0.95
        pane[..., :3] = pane[..., :3] * (1 - al) + tint * al
        pane[..., 3:] = pane[..., 3:] * (1 - al) + 255 * al

    @staticmethod
    def _dots(out, px, x, y, light, colour, size: int = 0):
        """Grains of coloured light laid over the picture: x, y in cells, light 0 to 1 each."""
        size = size or max(1, px // 2)
        h, w = out.shape[:2]
        colour = np.array((*colour[::-1], 255), np.float32)
        x, y, light = (np.asarray(v, np.float32).ravel() for v in np.broadcast_arrays(x, y, light))
        x, y, light = (x * px).astype(np.int32), (y * px).astype(np.int32), np.clip(light, 0, 1)
        for i in range(size):
            for j in range(size):
                xi, yi = x + i, y + j
                ok = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h) & (light > 0.03)
                a, at = light[ok][:, None], (yi[ok], xi[ok])
                was = out[at].astype(np.float32)
                out[at] = was + (colour - was) * a

    @classmethod
    def _note(cls, out, px, x, y, colour, much: float, two: bool = False):
        """A note of music; `two`: a pair under one beam."""
        if much < 0.05:
            return
        lay, ink = np.zeros_like(out), _ink(colour)
        a = np.linspace(0, 2 * np.pi, 12, endpoint=False)
        head, stem = np.cos(a) * (1.45 - 0.45j) + np.sin(a) * (-0.35 + 1.0j), 1.25 - 0.3j      # a leaning oval
        z = complex(x, y)
        for d in ((0.0, 3.4) if two else (0.0,)):
            cls._shape(lay, px, z + d + head, ink)
            cls._line(lay, px, [z + d + stem, z + d + stem - 5.1j], ink, 0.75)
        cls._line(lay, px, [z + 1.0 - 5.2j, z + 4.9 - 5.2j] if two else [z + 1.2 - 5.4j, z + 2.7 - 4.3j, z + 2.9 - 2.8j], ink, 1.2 if two else 0.9)
        x0, y0, x1, y1 = box = cls._box(px, x - 3, y - 7, x + 8, y + 3)
        if x1 > x0 and y1 > y0:
            cls._over(out, cv2.convertScaleAbs(lay[y0:y1, x0:x1], alpha=min(1.0, much)), box)

    def _light(self, out, name: str, at: dict, px: int, tint, t: float, aim: tuple = (1.0, 0.0), beats: float = 0.0):
        """The light a move gives off: a shield, sparks, a glass to look through..."""
        (cx, cy), hands, r = at["chest"], at["hands"], self.phase
        white = tuple(255 - (255 - c) * 0.35 for c in tint)
        if name == "shield":
            n, ax = 300, 1 if aim[0] >= 0 else -1
            a = (r[:n] / 6.283 - 0.5) * 2.5
            ring = 27 + (self.size[:n] * 5).astype(int) * 1.5
            x, y = cx + ax * np.cos(a) * ring * 0.86, cy + np.sin(a) * ring * 1.05
            self._dots(out, px, x, y, (0.45 + 0.5 * np.sin(t * 9 + a * 6 + ring)) * (1 - np.abs(a) / 1.5), white, px)
        elif name == "bolts":
            n = math.hypot(*aim) or 1
            ux, uy = aim[0] / n, aim[1] / n
            for i, (hx, hy) in enumerate(hands):
                k = (t * 2.4 + i * 0.5) % 1
                s = np.linspace(0, 1, 26)
                d = 3 + (k * 34) - s * 9
                x, y = hx + ux * d - uy * np.sin(s * 9 + t * 30) * 0.9, hy + uy * d + ux * np.sin(s * 9 + t * 30) * 0.9
                self._dots(out, px, x, y, (1 - s) * (1 - k) * 1.3 * (d > 0), white, px)
        elif name in ("burst", "trail"):
            n = 70
            k = (t * (0.9 + 0.5 * self.size[:n]) + r[:n] / 6.283) % 1
            hx, hy = hands[1] if name == "burst" else (cx, cy + 14)
            self._dots(out, px, hx + np.cos(r[:n] * 3) * k * 15, hy + np.sin(r[:n] * 3) * k * 13 + 7 * k * k, (1 - k) ** 1.2, white, px)
            if name == "burst":
                self._dots(out, px, hands[0][0] + np.cos(r[n:2 * n] * 3) * k * 15, hands[0][1] + np.sin(r[n:2 * n] * 3) * k * 13 + 7 * k * k, (1 - k) ** 1.2 * 0.8, white, px)
        elif name == "swirl":
            s = np.linspace(0, 1, 90)
            for i in range(2):
                a = s * 9 + t * 8.5 + i * math.pi
                self._dots(out, px, cx + np.cos(a) * (9 + 13 * s), cy + 22 - 50 * s, (0.4 + 0.6 * np.sin(a)) * 0.9, white, px)
        elif name == "aura":
            a = np.linspace(0, 2 * np.pi, 110)
            for i in range(3):
                k = (t * 0.33 + i / 3) % 1
                self._dots(out, px, cx + np.cos(a) * (8 + 25 * k), cy + 2 + np.sin(a) * (8 + 25 * k), math.sin(math.pi * k) * 0.65, white)
        elif name == "sweep":
            n = 90
            s = math.sin(t * 3.6)
            k = (t * 1.3 + r[:n] / 6.283) % 1
            hx, hy = (hands[0][0] + hands[1][0]) / 2, max(hands[0][1], hands[1][1])
            self._dots(out, px, hx + (self.size[:n] - 0.5) * 16 - s * k * 9, hy + 5 + np.sin(r[:n]) * 5 - k * 5, (1 - k) * 0.9, white, px)
        elif name == "lens":
            hx, hy = max(hands, key=lambda p: -p[1])
            a = np.linspace(0, 2 * np.pi, 80)
            self._blob(out, px, hx, hy - 4.5, 4.2, 4.2, white, 0.22, 0.2)
            self._dots(out, px, hx + np.cos(a) * 4.6, hy - 4.5 + np.sin(a) * 4.6, 0.95, white, px)
        elif name == "notes":
            for i in range(3):
                k = (t * 0.33 + i / 3) % 1
                self._note(out, px, cx + (18 + 4 * math.sin(k * 7 + i)) * (1 if i % 2 else -1), cy + 4 - 34 * k, white, math.sin(math.pi * k), i == 1)
        elif name == "dance":
            q, bright = beats % 1.0, _mix(tint, WHITE, 0.12)
            hit = math.exp(-3.6 * q)                                          # 1 on the beat, gone before the next
            self._floor(out, px, at["foot"], tint, white, q, hit)
            for i in range(4):                                                # notes rise, a new one every other beat
                k = (beats / 8 + i / 4) % 1
                self._note(out, px, cx + (21 + 3.5 * math.sin(k * 8 + i)) * (1 if i % 2 else -1) - 1, cy + 14 - 42 * k, bright, math.sin(math.pi * k) * (0.75 + 0.25 * hit), i % 3 == 0)
            n = 26                                                            # and sparks jump off his hands on the beat
            for i, (hx, hy) in enumerate(hands):
                a, far = r[i * n:(i + 1) * n] + int(beats) * 1.7, (2.5 + 9 * self.size[i * n:(i + 1) * n]) * (1 - (1 - q) ** 2)
                self._dots(out, px, hx + np.cos(a) * far, hy + np.sin(a) * far + 5 * q * q, (1 - q) ** 1.5, white, max(1, px // 2))

    @staticmethod
    def _floor(out, px, x, tint, white, q: float, hit: float):
        """Light on the floor under him while he dances: a glow that jumps on the beat and a ring that runs outwards. It lies behind him."""
        y, far = FLOOR - 0.8, 27.0
        x0, x1, y0, y1 = max(0, int((x - far) * px)), min(W * px, int((x + far) * px)), int((y - 4.2) * px), H * px
        xx, yy = (np.arange(x0, x1, dtype=np.float32) + 0.5) / px - x, ((np.arange(y0, y1, dtype=np.float32) + 0.5) / px - y) * 6.6
        d = np.sqrt(xx * xx + (yy * yy)[:, None])
        glow = np.clip(1 - d / (17 + 5 * hit), 0, 1) * (0.22 + 0.45 * hit)
        ring = np.exp(-((d - 11 - 13 * q) / 1.7) ** 2) * (1 - q) * 0.95 + np.exp(-((d - 15.5) / 1.1) ** 2) * (0.30 + 0.4 * hit)
        a, b = np.minimum(glow + ring, 0.95)[..., None], out[y0:y1, x0:x1]
        colour = np.array((*tint[::-1], 255), np.float32) + (np.array((*white[::-1], 255), np.float32) - np.array((*tint[::-1], 255), np.float32)) * np.minimum(ring, 1)[..., None]
        b[:] = b + colour * a * (1 - b[..., 3:] * np.float32(1 / 255))

    @staticmethod
    def _done(out) -> np.ndarray:
        out = out if out.dtype == np.uint8 else np.clip(out, 0, 255).astype(np.uint8)
        a = cv2.threshold(out[..., 3], 6, 255, cv2.THRESH_TOZERO)[1]           # (the faintest light must not catch the mouse)
        return cv2.min(out, cv2.merge([a, a, a, a]))                           # and no colour is brighter than its alpha

    # ── pictures ──
    def draw(self, p: dict, t: float, px: int, tint, spread: float = 0.62, wind: float = 0.0, level: float = 0.0, screen: bool = False,
             light_as: str = "", since: float = 0.0, aim: tuple = (1.0, 0.0), flow: float = 0.0, beats: float = 0.0) -> np.ndarray:
        """Him, now: blue, green, red, alpha, multiplied by the alpha as Windows wants it.
        `flow`: how fast he goes sideways, -1 to 1; `beats`: where the song is (whole numbers are beats)."""
        p, t, level, since, beats, tint = _plain(p), float(t), float(level), float(since), float(beats), tuple(map(float, tint))
        x, y, light, k, at = self.place(p, t, spread, wind, flow)
        out = self._figure(p, at, px, tint, t, level)
        self._dust(out, x, y, light, k, px, tint)
        self._glow(out, px, tint)
        if self.festive:
            self._feast(out, at, px, t)
        if screen:
            self._screen(out, p, at, px, tint, t)
        if light_as:
            self._light(out, light_as, at, px, tint, since, aim, beats)
        return self._done(out)

    def folding(self, p: dict, t: float, k: float, px: int, tint, radius: float = 9.5) -> np.ndarray:
        """Between the orb (k = 0) and him (k = 1): every grain flies to its own place, and then he takes shape."""
        p, t, tint = _plain(p), float(t), tuple(map(float, tint))
        r, glass = radius * 0.74, max(0.0, 1 - k / 0.38)                       # (as big as the orb he becomes: web/dot.js at rest)
        if k <= 0:                                                            # still the orb: nothing of him to work out
            return self._done(self._lay(*self._gather(t, r), self.glint, np.full(self.total, 0.75, np.float32), px, tint, 0.0, (r, glass)))
        x0, y0, light, hue, at = self.place(p, t)
        late = self.size * 0.4
        e = np.clip(k * 1.4 - late, 0, 1)
        e = e * e * (3 - 2 * e)
        swirl = np.sin(np.pi * e) * 9
        ox, oy = self._gather(t, r)
        x = ox + (x0 - ox) * e + swirl * np.cos(self.phase + k * 5)
        y = oy + (y0 - oy) * e + swirl * np.sin(self.phase + k * 5)
        out = self._lay(x, y, light * e + (self.glint + 0.5 * min(1.0, k * 3)) * (1 - e), hue * e + 0.75 * (1 - e), px, tint, min(1.0, k * 2.5), (r, glass))
        if k > 0.55:
            f = min(1.0, (k - 0.55) / 0.42)
            f = f * f * (3 - 2 * f)
            him = self._figure(p, at, px, tint, t, 0.0, f)
            self._dust(him, x0, y0, light, hue, px, tint)
            self._glow(him, px, tint)
            out = cv2.addWeighted(out.astype(np.float32), 1 - f, him.astype(np.float32), f, 0)
        return self._done(out)
