"""How Junior's figure looks: a calm, winged being of white, see-through star dust that floats, with a light in the chest that is the orb.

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
WHITE = (255, 255, 255)

_r = np.random.default_rng(11)


def _u(n):
    return _r.random(n).astype(np.float32)


def _disc(n):
    a, r = _u(n) * 2 * np.pi, np.sqrt(_u(n))
    return np.cos(a) * r, np.sin(a) * r


def _mix(a, b, k: float) -> tuple:
    return tuple(x + (y - x) * k for x, y in zip(a, b, strict=True))


def _ink(colour, alpha: float = 1.0) -> tuple:
    """Red, green, blue and how solid: as the picture stores it."""
    r, g, b = colour
    return int(b * alpha), int(g * alpha), int(r * alpha), int(255 * alpha + 0.999)


# ── his measures: tables he is cut from (cells) ──
ROWS = (  # feathers: how many, from where to where along the wing's bone, how long, how wide, how much tint, how solid
    (11, 0.10, 1.00, 1.00, 2.5, 0.42, 0.50), (9, 0.08, 0.97, 0.58, 2.3, 0.24, 0.64), (7, 0.06, 0.92, 0.30, 2.1, 0.08, 0.80))
_FT = np.array([0, 0.25, 0.55, 0.80, 0.94, 1.0, 0.94, 0.80, 0.55, 0.25], np.float32)          # one feather: along it, and to the side
_FN = np.array([-0.45, -0.85, -1.0, -0.82, -0.45, 0, 0.45, 0.82, 1.0, 0.85], np.float32)
_FU = np.concatenate([np.linspace(a, b, n) for n, a, b, *_ in ROWS]).astype(np.float32)
_FL, _FW, _FK, _FA = (np.concatenate([np.full(r[0], r[i], np.float32) for r in ROWS]) for i in (3, 4, 5, 6))
_FROW = np.concatenate([np.full(r[0], i) for i, r in enumerate(ROWS)])
_TV = np.array([-0.07, -0.02, 0.05, 0.13, 0.30, 0.52, 0.72, 0.88, 1.0], np.float32)          # torso: neck, shoulders, waist, hips
_TH = np.array([2.3, 4.0, 7.0, 7.7, 6.8, 5.5, 4.7, 5.0, 5.6], np.float32)
_SV = np.linspace(0, 1, 11, dtype=np.float32)                                                # the skirt of the robe, from hips to hem
_FACE = np.linspace(0, 2 * np.pi, 26, endpoint=False)
_FACE = np.stack([np.cos(_FACE) * (6.7 - 1.7 * np.clip(np.sin(_FACE), 0, 1) ** 2.2), np.sin(_FACE) * np.where(np.sin(_FACE) > 0, 7.3, 7.0)], 1)
CURLS = np.array([(-6.1, -1.6, 1.5), (6.1, -1.6, 1.5), (-6.0, -4.0, 2.1), (6.0, -4.0, 2.1), (-4.3, -6.4, 2.4), (4.5, -6.3, 2.4), (-1.6, -7.9, 2.6), (1.9, -7.8, 2.6), (0.2, -6.4, 3.0)], np.float32)
FRINGE = np.array([(-5.4, -3.9, 1.5), (-3.5, -5.2, 1.8), (-1.0, -5.9, 1.9), (1.7, -5.8, 1.9), (4.0, -4.9, 1.7), (5.6, -3.7, 1.4)], np.float32)
_LOCKS = np.concatenate([CURLS, FRINGE])
_EU = np.linspace(-1, 1, 11)                                                                 # across an eye
_ARC = np.sqrt(1 - _EU ** 2)
_MU = np.linspace(-1, 1, 9)                                                                  # across the mouth
_BLOOM = 8                                                                                   # the glow is made on a picture this much smaller


class Spirit:
    N = {"head": 330, "body": 330, "robe": 1150, "arm": 120, "wing": 640, "halo": 90, "motes": 80}

    def __init__(self):
        n = self.N
        self.head, self.hair = _disc(n["head"]), (_u(n["head"]) * len(_LOCKS)).astype(int)
        self.skin = np.arange(n["head"]) < 40                                # a few grains on the face, the rest in his hair
        self.body = _u(n["body"]) * 2 - 1, _u(n["body"])
        self.robe = _u(n["robe"]) * 2 - 1, _u(n["robe"]) ** 0.75
        self.arms = [(_u(n["arm"]), _u(n["arm"]) * 2 - 1) for _ in range(2)]
        self.wings = [((_u(n["wing"]) * len(_FU)).astype(int), _u(n["wing"]) ** 0.55, _u(n["wing"]) * 2 - 1) for _ in range(2)]
        self.halo = np.linspace(0, 2 * np.pi, n["halo"], endpoint=False, dtype=np.float32)
        self.motes = _u(n["motes"]), _u(n["motes"]), _u(n["motes"])
        total = n["head"] + n["body"] + n["robe"] + 2 * n["arm"] + 2 * n["wing"] + n["halo"] + n["motes"]
        self.phase, self.pace, self.size = _u(total) * 6.283, 0.6 + _u(total) * 1.6, _u(total)
        self.big = np.nonzero(self.size > 0.86)[0]
        k = np.arange(total)
        a = k * 2.39996
        self.orb = (np.sqrt((k + 0.5) / total) * np.cos(a)).astype(np.float32), (np.sqrt((k + 0.5) / total) * np.sin(a)).astype(np.float32)
        self.total = total

    # ── where every grain is ──
    def place(self, p: dict, t: float, spread: float = 0.62, wind: float = 0.0, flow: float = 0.0):
        """(x, y, light, how much of the tint) of every grain, in cells; and where the parts of him are, for the shapes.
        `flow`: how fast he goes sideways (-1 to 1). What hangs loose stays behind it, the more the farther it is from him."""
        yaw, turn = p["yaw"], abs(p["yaw"])
        flow = max(-1.3, min(1.3, flow))
        low = max(0.0, min(1.0, (p["hip"] - 5) / 20.5))                       # 1 upright, 0 sitting on the floor
        bob = math.sin(t * 1.15) * 1.5 * (0.35 + 0.65 * low)
        bx, by = CX + p["x"], FLOOR - p["air"] - HOVER * (0.3 + 0.7 * low) - bob
        hx, hy = bx, by - p["hip"]
        up = 19.5 + p["breath"] * 0.8
        sx, sy = hx + math.sin(p["lean"]) * up, hy - math.cos(p["lean"]) * up
        at = {"s": (sx, sy), "h": (hx, hy), "low": low, "foot": bx, "chest": ((sx * 0.72 + hx * 0.28) + yaw * 2.2, sy * 0.72 + hy * 0.28)}
        X, Y, L, K = [], [], [], []

        def add(x, y, light, tint):
            X.append(x)
            Y.append(y)
            L.append(np.broadcast_to(np.asarray(light, np.float32), x.shape))
            K.append(np.broadcast_to(np.asarray(tint, np.float32), x.shape))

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
            f, v, s = self.wings[i]
            w = _FW[f] * s * np.sin(np.pi * np.clip(0.12 + 0.8 * v, 0, 1)) * 0.95
            add(sx + x[f] + dx[f] * long[f] * v - dy[f] * w, sy + y[f] + dy[f] * long[f] * v + dx[f] * w, 0.25 + 0.75 * v * (np.abs(s) < 0.45), 0.25 + 0.6 * v)
        at["wings"] = wings

        # the robe: no legs, it thins out into dust
        long = max(9.0, p["hip"] + 1)

        def skirt(v):
            half = (5.6 + 6.6 * v ** 1.35 + 6.5 * (1 - low) * v) * (1 - 0.25 * turn)
            return half, hx + (np.sin(t * 1.5 - v * 3.0) * 1.3 - wind * 6 * v - flow * 8.5 * v ** 1.3) * v, hy - 0.5 + v * long - abs(flow) * 2.0 * v * v
        s, v = self.robe
        half, mid, y = skirt(v)
        add(mid + s * half, y + np.sin(s * 5 + t) * 1.2 * v, (0.25 + 0.75 * np.clip(v * 1.6, 0, 1)) * (1.05 - v) ** 0.45, 0.10 + 0.75 * v)
        at["skirt"] = skirt(_SV)

        # the body
        s, v = self.body
        half = np.interp(v, _TV, _TH) * (1 - 0.28 * turn)
        add(sx + (hx - sx) * v + s * half * 0.94, sy + (hy - sy) * v, 0.30 + 0.5 * np.abs(s), 0.10 + 0.5 * np.abs(s))

        # arms in wide sleeves
        lift, wide, arms = p["lift"] * 2.2, 7.0 * (1 - 0.55 * turn), []
        for i, side in enumerate((-1, 1)):
            n = "lr"[i]
            jx, jy = sx + side * wide, sy + 2.4 - lift
            ex, ey, wx, wy = joint(jx, jy, jx + p[n + "x"], jy + p[n + "y"], UPPER, FORE, p[n + "b"])
            arms.append((jx, jy, ex, ey, wx, wy))
            u, s = self.arms[i]
            a, b = np.clip(u * 2, 0, 1), np.clip(u * 2 - 1, 0, 1)
            d = math.hypot(wx - jx, wy - jy) or 1
            x, y, r = jx + (ex - jx) * a + (wx - ex) * b, jy + (ey - jy) * a + (wy - ey) * b, 1.8 + 1.2 * b
            add(x - (wy - jy) / d * s * r, y + (wx - jx) / d * s * r, 0.30 + 0.5 * np.abs(s), 0.15 + 0.5 * np.abs(s))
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
        add(fx + x * c - y * s, fy + x * s + y * c, np.where(self.skin, 0.25, 0.35 + 0.65 * (uy < 0.1)), np.where(self.skin, 0.1, 0.25))

        # the halo turns; motes rise around him
        a = self.halo + t * 0.5
        ox, oy = fx + s * 12.6 - flow * 2.2, fy - 12.8 * c + math.sin(t * 1.15 - 0.5) * 0.5
        at["halo"] = ox, oy
        add(ox + np.cos(a) * 7.0, oy + np.sin(a) * 1.8, 0.45 + 0.5 * np.sin(a * 2 - t * 1.6), 0.35)
        a, b, c = self.motes
        rise = (b + t * (0.02 + 0.045 * c)) % 1
        add(bx + (a - 0.5) * 58 + np.sin(t * 0.8 + c * 6) * 2.5 - wind * 6 - flow * 5, by - rise * 66, np.sin(np.pi * rise) * (0.35 + 0.65 * c), 0.8)

        x, y, k = np.concatenate(X), np.concatenate(Y), np.concatenate(K)
        drift = 0.18 + 0.45 * k
        x = x + np.sin(t * self.pace + self.phase) * drift
        y = y + np.cos(t * self.pace * 0.8 + self.phase * 1.7) * drift
        light = np.concatenate(L) * (0.72 + 0.38 * np.sin(t * self.pace * 1.9 + self.phase * 3))
        return x, y, light, k, at

    # ── light ──
    def _lay(self, x, y, light, k, px: int, tint, body: float = 1.0) -> np.ndarray:
        """Grains to a picture: float layers (blue, green, red, alpha), multiplied by the alpha."""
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
        xx, yy = (np.arange(x0, x1, dtype=np.float32) + 0.5 - x) / rx, (np.arange(y0, y1, dtype=np.float32) + 0.5 - y) / ry
        a = (1 + soft - np.sqrt(xx * xx + (yy * yy)[:, None])) * (0.5 / soft)
        a = (np.minimum(np.maximum(a, 0), 1) * alpha)[..., None]
        b = out[y0:y1, x0:x1]
        b[:] = b + (np.array((*colour[::-1], 255), np.float32) - b) * a

    @staticmethod
    def _shape(out, px, pts, ink, line=None, wide: float = 0.4):
        """A filled shape with smooth edges, from points in cells; and its outline, `wide` cells thick."""
        q = np.rint((np.asarray(pts) * px - 0.5) * 16).astype(np.int32)
        cv2.fillPoly(out, [q], ink, cv2.LINE_AA, 4)
        if line:
            cv2.polylines(out, [q], True, line, max(1, round(wide * px)), cv2.LINE_AA, 4)

    @staticmethod
    def _line(out, px, pts, ink, wide: float = 0.4):
        """A stroke with round ends, `wide` cells: cut as a shape, since cv2's own lines only come in whole pixels."""
        q = np.asarray(pts, float) * px - 0.5
        d = np.empty_like(q)
        d[1:-1], d[0], d[-1] = q[2:] - q[:-2], q[1] - q[0], q[-1] - q[-2]
        d *= (max(0.55, wide * px / 2) / np.maximum(np.sqrt((d * d).sum(1)), 1e-6))[:, None]
        n = np.stack([-d[:, 1], d[:, 0]], 1)
        a, b = 0.7 * (d[0] + n[0]), 0.7 * (d[0] - n[0])
        e, f = 0.7 * (d[-1] + n[-1]), 0.7 * (d[-1] - n[-1])
        q = np.concatenate([[q[0] - b, q[0] - d[0], q[0] - a], q - n, [q[-1] + f, q[-1] + d[-1], q[-1] + e], (q + n)[::-1]])
        cv2.fillPoly(out, [np.rint(q * 16).astype(np.int32)], ink, cv2.LINE_AA, 4)

    @staticmethod
    def _over(out, layer, box, fade=None):
        """One picture over another, inside a box (x0, y0, x1, y1). `fade`: how much of it, row by row."""
        x0, y0, x1, y1 = box
        top = layer[y0:y1, x0:x1].astype(np.float32)
        if fade is not None:
            top *= fade[:, None, None]
        b = out[y0:y1, x0:x1]
        b[:] = b * (1 - top[..., 3:] * (1 / 255)) + top

    @staticmethod
    def _box(px, x0, y0, x1, y1) -> tuple:
        return max(0, int(x0 * px)), max(0, int(y0 * px)), max(0, min(W * px, int(x1 * px) + 1)), max(0, min(H * px, int(y1 * px) + 1))

    @staticmethod
    def _rim(layer, box, px, colour, much: float, wide: float = 1.0):
        """Shade a layer's edges with a colour: that makes it round, and lets white stand out on white."""
        x0, y0, x1, y1 = box
        part = layer[y0:y1, x0:x1]
        if not part.size:
            return
        a = part[..., 3]
        inner = cv2.GaussianBlur(a, (0, 0), wide * px, borderType=cv2.BORDER_CONSTANT).astype(np.float32)
        a = a.astype(np.float32)
        k = np.clip((a - inner) * 2.0 / (a + 1), 0, 1)[..., None] * much
        rgb = part[..., :3]
        rgb[:] = rgb + (a[..., None] * (np.array(colour[::-1], np.float32) / 255) - rgb) * k

    # ── his parts, from the back to the front ──
    def _wings(self, out, at, px, tint):
        fills = [_ink(_mix(WHITE, tint, k), a) for k, a in zip(_FK, _FA, strict=True)]
        edge = [_ink(_mix(_mix(tint, WHITE, 0.10 + 0.22 * r), (30, 40, 90), 0.20), 0.62 + 0.1 * r) for r in range(3)]
        for x, y, dx, dy, long, side in at["wings"]:
            bend = _FT ** 2 * 0.10                                            # feathers curve towards the body
            along, off = long[:, None] * _FT, _FW[:, None] * _FN * (0.85 + 0.15 * _FL[:, None]) - side * long[:, None] * bend
            q = np.stack([x[:, None] + dx[:, None] * along - dy[:, None] * off, y[:, None] + dy[:, None] * along + dx[:, None] * off], 2)
            q = np.rint((q * px - 0.5) * 16).astype(np.int32)
            for i, r in enumerate(_FROW):
                cv2.fillPoly(out, [q[i]], fills[i], cv2.LINE_AA, 4)
                cv2.polylines(out, [q[i]], True, edge[r], 1, cv2.LINE_AA, 4)
            n = ROWS[0][0]
            self._line(out, px, np.stack([x[:n], y[:n] + 0.4], 1), _ink(_mix(WHITE, tint, 0.10), 0.92), 1.7)      # the bone

    def _robe(self, out, p, at, px, tint, t):
        (sx, sy), (hx, hy), turn = at["s"], at["h"], abs(p["yaw"])
        half, mid, y = at["skirt"]
        th, c = _TH * (1 - 0.28 * turn), np.array(at["s"]) + np.array([hx - sx, hy - sy]) * _TV[:, None]
        left = np.concatenate([np.stack([c[:, 0] - th, c[:, 1]], 1), np.stack([mid - half, y], 1)[1:]])
        right = np.concatenate([np.stack([c[:, 0] + th, c[:, 1]], 1), np.stack([mid + half, y], 1)[1:]])
        lay = np.zeros_like(out)
        light, shade, dark = _ink(_mix(WHITE, tint, 0.05), 0.82), _ink(_mix(WHITE, tint, 0.48), 0.78), _ink(_mix(tint, (30, 40, 90), 0.30), 0.90)
        self._shape(lay, px, np.concatenate([left, right[::-1]]), light)
        for i, s in enumerate((-0.80, -0.38, 0.06, 0.48, 0.86)):               # folds that open towards the hem
            s = s + p["yaw"] * 0.18
            w = (0.03 + 0.10 * _SV) * (1 + 0.5 * np.sin(t * 0.9 + i * 2.1 + _SV * 2))
            a, b = mid + half * (s - w), mid + half * (s + w)
            self._shape(lay, px, np.concatenate([np.stack([a, y], 1), np.stack([b, y], 1)[::-1]]), shade)
        q = 0.5 * p["yaw"]                                                    # the sash, and its end that hangs down and trails
        band = [np.array([hx + (sx - hx) * k, hy + (sy - hy) * k]) for k in (0.31, 0.17)]
        w = np.interp([0.69, 0.83], _TV, _TH) * (1 - 0.28 * turn) + 0.25
        self._shape(lay, px, [band[0] - (w[0], 0), band[0] + (w[0] * 0.2, 0.6), band[0] + (w[0], 0), band[1] + (w[1], 0), band[1] + (w[1] * 0.2, 0.7), band[1] - (w[1], 0)], _ink(tint, 0.95), dark, 0.3)
        v = _SV[:8]
        rx, ry = hx + (2.6 + 3 * q) + (mid[:8] - hx) * 1.25 + v * 1.5, y[:8] - 2.2
        self._shape(lay, px, np.concatenate([np.stack([rx - 0.8 - v * 0.5, ry], 1), np.stack([rx + 0.8 + v * 0.7, ry + v * 1.2], 1)[::-1]]), _ink(tint, 0.95), dark, 0.3)
        cx, cy = at["chest"]                                                  # the collar runs down to the light in his chest
        for side in (-1, 1):
            a = np.array([sx + side * 2.6 * (1 - 0.3 * turn) + p["yaw"], sy - 1.6])
            self._shape(lay, px, [a - (side * 0.6, 0.2), a + (side * 1.7, 0.9), (cx + side * 1.0, cy - 0.6), (cx - side * 0.3, cy - 1.2)], _ink(tint, 0.95), dark, 0.3)
        box = self._box(px, min(left[:, 0].min(), rx.min()) - 2, sy - 3, max(right[:, 0].max(), rx.max()) + 3, y[-1] + 2)
        self._rim(lay, box, px, _mix(tint, (30, 40, 90), 0.22), 0.9)
        rows = (np.arange(box[1], box[3]) + 0.5) / px
        v = np.clip((rows - y[0]) / max(1.0, y[-1] - y[0]), 0, 1)
        self._over(out, lay, box, (np.clip(1.12 - v, 0, 1) ** 1.25).astype(np.float32))       # it thins out downwards

    def _halo(self, out, at, px, tint, front: bool):
        x, y = at["halo"]
        a = np.linspace(0, np.pi, 16) + (0 if front else np.pi)
        q = np.stack([x + np.cos(a) * 7.0, y + np.sin(a) * 1.8], 1)
        self._line(out, px, q, _ink(tint, 0.75), 1.1)
        self._line(out, px, q, _ink(_mix(WHITE, tint, 0.12), 0.95), 0.5)

    def _face(self, out, p: dict, at: dict, px: int, tint, t: float):
        (fx, fy), (c, s), yaw, turn = at["face"], at["head"], p["yaw"], abs(p["yaw"])
        deep, ink = _mix(tint, (18, 22, 60), 0.78), _mix(tint, (24, 30, 80), 0.50)

        def put(q):                                                          # from the head's own cells to the picture's
            q = np.asarray(q, float)
            return np.stack([fx + q[..., 0] * c - q[..., 1] * s, fy + q[..., 0] * s + q[..., 1] * c], -1)
        hair, curl = _ink(_mix(tint, WHITE, 0.22), 0.96), _ink(_mix(tint, (30, 40, 90), 0.22), 0.96)

        def locks(which):
            q = put(which[:, :2])
            for (x, y), r in zip(q, which[:, 2], strict=True):
                m = (round((x * px - 0.5) * 16), round((y * px - 0.5) * 16))
                cv2.circle(out, m, round(r * px * 16), hair, -1, cv2.LINE_AA, 4)
                cv2.ellipse(out, m, (round(r * px * 13), round(r * px * 13)), 0, 20, 160, curl, 1, cv2.LINE_AA, 4)
        locks(at["locks"][:len(CURLS)])
        skin = _FACE + np.array([yaw * 0.5, 0]) + np.stack([yaw * 0.9 * np.clip(_FACE[:, 1] / 7, 0, 1), np.zeros(len(_FACE))], 1)
        self._shape(out, px, put(skin), _ink(_mix(WHITE, tint, 0.10), 0.98), _ink(_mix(tint, WHITE, 0.25), 0.98), 0.35)
        m, down = yaw * 2.7, p["nod"] * 0.7
        q = put([(m * 0.4 - 0.4, 0.8 + down * 0.5)])[0]
        self._blob(out, px, *q, 4.4, 4.8, WHITE, 0.9, 0.45)                    # light from inside
        happy = min(1.0, max(0.0, (p["smile"] - 0.55) / 0.35))
        warm = _mix((255, 130, 140), tint, 0.25)
        for side in (-1, 1):
            q = put([(m + side * 4.3 * (1 - 0.25 * turn), 3.1 + down)])[0]
            self._blob(out, px, *q, 1.5, 0.95, warm, 0.20 + 0.25 * happy, 0.9)
        locks(at["locks"][len(CURLS):])

        # eyes: white, a wide iris in his tint, a dark rim above; the lids meet in a curve, upwards when he smiles
        shut = min(1.0, max(0.0, p["lid"]))
        wide = 1 + 0.12 * max(0.0, p["brow"] - 0.9)
        gx, gy = max(-1, min(1, p["ex"])) * 0.75, max(-1, min(1, p["ey"])) * 0.6
        for side in (-1, 1):
            far = 0.45 * turn if side * yaw > 0 else 0.10 * turn
            x0, y0, rx, ry = m + side * 2.85 * (1 - 0.20 * turn), 0.7 + down, 1.75 * (1 - far), 2.15 * wide
            meet = (0.75 - 1.55 * happy) * _ARC + 0.35 * happy
            top, low = -ry * _ARC, ry * 0.92 * _ARC
            top, low = top + (meet - top) * shut, low + (meet - low) * max(shut, 0.42 * happy)
            ex = x0 + _EU * rx
            lid = put(np.stack([ex, y0 + top], 1))
            if shut < 0.75:
                self._shape(out, px, np.concatenate([lid, put(np.stack([ex, y0 + low], 1))[::-1]]), _ink(WHITE))
                for size, colour, dip in ((1.0, deep, 0.0), (0.68, _mix(tint, WHITE, 0.10), 0.45), (0.36, deep, 0.05)):
                    r = 1.32 * size * (1 - far)
                    u = np.clip(gx + _EU * r, -rx * 0.97, rx * 0.97)              # what the lids leave of it
                    a = np.maximum(gy + dip - 1.75 * size * _ARC, np.interp(u, _EU * rx, top))
                    b = np.minimum(gy + dip + 1.75 * size * _ARC, np.interp(u, _EU * rx, low))
                    if (b > a).any():
                        b = np.maximum(a, b)
                        self._shape(out, px, put(np.concatenate([np.stack([x0 + u, y0 + a], 1), np.stack([x0 + u, y0 + b], 1)[::-1]])), _ink(colour))
                if shut < 0.45:
                    q = put([(x0 + gx + 0.5, y0 + gy - 0.75 + 0.5 * shut)])[0]
                    self._blob(out, px, *q, 0.46, 0.46, WHITE, 1.0, 0.35)
            self._line(out, px, lid, _ink(deep), 0.5)
            b, sad = p["brow"], max(0.0, min(1.0, -p["smile"])) * (p["brow"] > 0)
            u = _EU[1:-1:2]                                                    # brow: inwards and down when cross, up when worried
            inner = -side * u
            y = -3.05 - 0.75 * max(0.0, b) - 0.42 * (1 - u * u) - inner * (0.75 * min(0.0, b) + 0.7 * sad)
            self._line(out, px, put(np.stack([x0 + u * 2.0 * (1 - far * 0.7), y0 + y], 1)), _ink(ink, 0.95), 0.5)

        self._line(out, px, put([(m * 1.35 - 0.35, 2.75 + down), (m * 1.35 + 0.1, 3.05 + down), (m * 1.35 + 0.5, 2.8 + down)]), _ink(_mix(tint, WHITE, 0.30)), 0.35)
        smile, open_ = max(-1.0, min(1.0, p["smile"])), min(1.0, max(0.0, p["mouth"]))
        mx, my, r = m * 1.12, 4.75 + down, (1.75 + 1.05 * max(0.0, smile)) * (1 - 0.25 * turn) * (1 - 0.32 * open_ * (1 - max(0.0, smile)))
        curve = (smile + 0.12) * 1.45 * (0.45 - _MU ** 2)
        x, arch = mx + _MU * r, np.sqrt(1 - _MU ** 2)
        if open_ > 0.08:
            top, low = my + curve - 0.9 * open_ * arch * (1 - 0.7 * max(0, smile)), my + curve + (0.4 + 2.1 * open_) * arch
            self._shape(out, px, put(np.concatenate([np.stack([x, top], 1), np.stack([x, low], 1)[::-1]])), _ink(_mix(deep, (70, 10, 40), 0.35)))
            if open_ > 0.3:                                                   # a tongue, so that it is a mouth and not a hole
                k = np.maximum(top + 0.2, low - 0.95 * open_ * arch - 0.2)
                self._shape(out, px, put(np.concatenate([np.stack([x, k], 1), np.stack([x, low - 0.25], 1)[::-1]])[[1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15, 16]]), _ink((255, 128, 140)))
        else:
            self._line(out, px, put(np.stack([x, my + curve], 1)), _ink(deep), 0.5)

    def _arms(self, out, p, at, px, tint):
        lay = np.zeros_like(out)
        sleeve, line, trim = _ink(_mix(WHITE, tint, 0.06), 0.94), _ink(_mix(tint, (30, 40, 90), 0.14), 0.94), _ink(tint, 0.96)
        skin, crease = _ink(_mix(WHITE, tint, 0.08), 0.98), _ink(_mix(tint, (30, 40, 90), 0.20), 0.98)
        grip = p.get("mic", 0.0) > 0.4
        for i, (jx, jy, ex, ey, wx, wy) in enumerate(at["arms"]):
            a, b = np.array([ex - jx, ey - jy]) / UPPER, np.array([wx - ex, wy - ey]) / FORE
            m = a + b
            m = m / (math.hypot(*m) or 1)
            j, e, w = np.array([jx, jy]), np.array([ex, ey]), np.array([wx, wy])
            na, nb, nm = (np.array([-v[1], v[0]]) for v in (a, b, m))
            # the hand first: the sleeve lies over its wrist
            side = 1 if i else -1
            open_ = 0.0 if grip and i else min(1.0, max(0.0, (jy + 7 - wy) / 9))     # hanging, the fingers are together; raised, they spread
            h = w + b * 1.0
            thumb = nb * (side if b[1] > -0.3 else -side) * -1
            tips = [h + (b * math.cos(k) + nb * math.sin(k)) * n for k, n in ((-0.62 * open_ - 0.12, 2.3), (-0.21 * open_ - 0.04, 2.75), (0.21 * open_ + 0.04, 2.75), (0.62 * open_ + 0.12, 2.25))]
            if grip and i:
                tips = []
            tips.append(h + thumb * (1.35 + 0.7 * open_) + b * (0.9 + 0.4 * open_))
            for colour, more in ((crease, 0.45), (skin, 0.0)):
                for q in tips:
                    self._line(lay, px, [h + (q - h) * 0.35, q], colour, 0.78 + more)
                cv2.circle(lay, tuple(int(round(v)) for v in (h * px - 0.5) * 16), round((1.42 + more * 0.5) * px * 16), colour, -1, cv2.LINE_AA, 4)
            c = w - b * 0.7
            for colour, more in ((line, 0.38), (sleeve, 0.0)):
                for o, end, n, r0, r1 in ((j, e, na, 2.1, 1.75), (e, c + b * more, nb, 1.75, 2.6)):
                    self._shape(lay, px, [o - n * (r0 + more), o + n * (r0 + more), end + n * (r1 + more), end - n * (r1 + more)], colour)
                for o, r in ((j, 2.1), (e, 1.75)):
                    cv2.circle(lay, tuple(int(round(v)) for v in (o * px - 0.5) * 16), round((r + more) * px * 16), colour, -1, cv2.LINE_AA, 4)
            self._line(lay, px, [c + nb * 2.4, c + b * 0.5, c - nb * 2.4], trim, 0.9)
        q = np.array(at["arms"]).reshape(-1, 2)
        box = self._box(px, *(q.min(0) - 5), *(q.max(0) + 5))
        self._rim(lay, box, px, _mix(tint, (30, 40, 90), 0.10), 0.7, 0.8)
        self._over(out, lay, box)

    def _heart(self, out, at, px, tint, t: float, level: float, beat: float = 1.0):
        x, y = at["chest"]                                                   # the light in his chest: the orb
        r = (1.75 + 0.25 * math.sin(t * 2.0) + 1.6 * min(1, level)) * beat
        self._blob(out, px, x, y, r * 2.1, r * 2.1, tint, 0.45, 0.9)
        self._blob(out, px, x, y, r, r, tint, 0.95, 0.6)
        self._blob(out, px, x - 0.25 * r, y - 0.3 * r, r * 0.45, r * 0.45, WHITE, 0.95, 0.7)

    def _mic(self, out, p, at, px, tint, much: float):
        """A microphone of light in his right hand, held to the mouth."""
        jx, jy, ex, ey, wx, wy = at["arms"][1]
        (fx, fy), (c, s) = at["face"], at["head"]
        x, y = p["yaw"] * 3.0, 5.2 + p["nod"] * 0.7
        hand = np.array([wx + (wx - ex) / FORE, wy + (wy - ey) / FORE])
        d = np.array([fx + x * c - y * s, fy + x * s + y * c]) - hand
        n = math.hypot(*d) or 1
        d, far = d / n, max(1.6, min(4.6, n - 2.6))
        lay, side = np.zeros_like(out), np.array([-d[1], d[0]])
        end, dark = hand + d * far, _mix(tint, (24, 26, 60), 0.62)
        self._shape(lay, px, [end + side * 0.95, end - side * 0.95, hand - d * 3.4 - side * 0.55, hand - d * 3.4 + side * 0.55], _ink(dark), _ink(_mix(tint, WHITE, 0.2)), 0.3)
        for r, colour in ((2.0, _mix(tint, WHITE, 0.15)), (1.55, _mix(WHITE, tint, 0.25))):
            cv2.circle(lay, tuple(int(round(v)) for v in (end * px - 0.5) * 16), round(r * px * 16), _ink(colour), -1, cv2.LINE_AA, 4)
        self._line(lay, px, [end - side * 1.6 - d * 0.9, end + side * 1.6 - d * 0.9], _ink(dark), 0.5)
        for k in (-0.5, 0.35):                                               # his fingers round it
            self._line(lay, px, [hand + side * 1.0 + d * k, hand - side * 1.0 + d * k], _ink(_mix(WHITE, tint, 0.12)), 0.7)
        self._blob(out, px, *end, 3.6, 3.6, tint, 0.40 * much, 0.95)
        lo, hi = np.minimum(end, hand - d * 3.4) - 3, np.maximum(end, hand - d * 3.4) + 3
        box = self._box(px, *lo, *hi)
        self._over(out, lay, box, np.full(max(0, box[3] - box[1]), much, np.float32))

    def _figure(self, p, at, px, tint, t, level: float, beat: float = 1.0) -> np.ndarray:
        """The shapes of him, without the dust."""
        out = np.zeros((H * px, W * px, 4), np.uint8)
        self._wings(out, at, px, tint)
        self._halo(out, at, px, tint, False)
        (sx, sy), (fx, fy) = at["s"], at["face"]
        self._robe(out, p, at, px, tint, t)
        self._shape(out, px, [(sx - 1.9, sy - 0.6), (sx + 1.9, sy - 0.6), (fx + 1.7, fy + 5), (fx - 1.7, fy + 5)], _ink(_mix(WHITE, tint, 0.45), 0.96))      # the neck, in his chin's shade
        self._heart(out, at, px, tint, t, level, beat)
        self._face(out, p, at, px, tint, t)
        self._halo(out, at, px, tint, True)
        self._arms(out, p, at, px, tint)
        if p.get("mic", 0.0) > 0.05:
            self._mic(out, p, at, px, tint, min(1.0, p["mic"]))
        return out

    def _dust(self, out, x, y, light, k, px: int, tint):
        """The grains, sharp, over the shapes."""
        h, w = out.shape[:2]
        x, y, b = (x * px).astype(np.int32), (y * px).astype(np.int32), self.big
        x, y = np.concatenate([x, x[b] + 1, x[b], x[b] + 1]), np.concatenate([y, y[b], y[b] + 1, y[b] + 1])      # one in seven is a bigger one
        light, k = np.concatenate([light, *[light[b] * 0.7] * 3]), np.concatenate([k, *[k[b]] * 3])
        ok = np.nonzero((x >= 0) & (x < w) & (y >= 0) & (y < h) & (light > 0.05))[0]
        at, flat = y[ok] * w + x[ok], out.reshape(-1, 4)
        a = np.minimum(light[ok] * 0.95, 1)[:, None]
        tone = np.array((*tint[::-1], 255), np.float32)
        colour = 255 + (tone - 255) * (0.65 * k[ok])[:, None]
        was = flat[at].astype(np.float32)
        flat[at] = was + (colour - was) * a

    @staticmethod
    def _glow(out, px: int, tint):
        """Soft light round him, under everything."""
        h, w = out.shape[:2]
        small = cv2.resize(out[..., 3], (w // _BLOOM, h // _BLOOM), interpolation=cv2.INTER_AREA)
        g = cv2.GaussianBlur(small, (0, 0), 0.32 * px).astype(np.float32) * (0.30 / 255)
        glow = cv2.resize(cv2.merge([g * c for c in (*map(float, tint[::-1]), 255.0)]), (w, h), interpolation=cv2.INTER_LINEAR)
        glow *= cv2.merge([255 - out[..., 3]] * 4) * np.float32(1 / 255)
        cv2.add(out, glow.astype(np.uint8), out)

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
        lay = np.zeros_like(out)
        for d in ((0.0, 3.4) if two else (0.0,)):
            cls._shape(lay, px, [(x + d + 1.45 * math.cos(a) - 0.35 * math.sin(a), y + 1.0 * math.sin(a) - 0.45 * math.cos(a)) for a in np.linspace(0, 6.283, 12, endpoint=False)], _ink(colour))
            cls._line(lay, px, [(x + d + 1.25, y - 0.3), (x + d + 1.25, y - 5.4)], _ink(colour), 0.45)
        cls._line(lay, px, [(x + 1.25, y - 5.3), (x + 4.65, y - 5.3)] if two else [(x + 1.25, y - 5.4), (x + 2.6, y - 4.2), (x + 2.8, y - 2.8)], _ink(colour), 0.9 if two else 0.6)
        box = cls._box(px, x - 3, y - 7, x + 8, y + 3)
        cls._over(out, lay, box, np.full(max(0, box[3] - box[1]), min(1.0, much), np.float32))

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
            q = beats % 1.0
            hit = math.exp(-3.6 * q)                                          # 1 on the beat, gone before the next
            self._floor(out, px, at["foot"], tint, white, q, hit)
            for i in range(4):                                                # notes rise, a new one every other beat
                k = (beats / 8 + i / 4) % 1
                self._note(out, px, cx + (21 + 3.5 * math.sin(k * 8 + i)) * (1 if i % 2 else -1) - 1, cy + 14 - 42 * k, white, math.sin(math.pi * k) * (0.75 + 0.25 * hit), i % 3 == 0)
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
        x, y, light, k, at = self.place(p, t, spread, wind, flow)
        out = self._figure(p, at, px, tint, t, level)
        self._dust(out, x, y, light, k, px, tint)
        self._glow(out, px, tint)
        if screen:
            self._screen(out, p, at, px, tint, t)
        if light_as:
            self._light(out, light_as, at, px, tint, since, aim, beats)
        return self._done(out)

    def folding(self, p: dict, t: float, k: float, px: int, tint, radius: float = 9.5) -> np.ndarray:
        """Between the orb (k = 0) and him (k = 1): every grain flies to its own place, and then he takes shape."""
        x0, y0, light, hue, at = self.place(p, t)
        late = self.size * 0.4
        e = np.clip(k * 1.4 - late, 0, 1)
        e = e * e * (3 - 2 * e)
        swirl = np.sin(np.pi * e) * 9
        ox, oy = CX + self.orb[0] * radius, ORB_Y + self.orb[1] * radius
        x = ox + (x0 - ox) * e + swirl * np.cos(self.phase + k * 5)
        y = oy + (y0 - oy) * e + swirl * np.sin(self.phase + k * 5)
        out = self._lay(x, y, light * e + 0.8 * (1 - e), hue * e + 0.75 * (1 - e), px, tint)
        if k > 0.55:
            f = min(1.0, (k - 0.55) / 0.42)
            f = f * f * (3 - 2 * f)
            him = self._figure(p, at, px, tint, t, 0.0, f)
            self._dust(him, x0, y0, light, hue, px, tint)
            self._glow(him, px, tint)
            out = cv2.addWeighted(out.astype(np.float32), 1 - f, him.astype(np.float32), f, 0)
        return self._done(out)
