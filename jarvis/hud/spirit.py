"""How Junior's figure looks: a calm, winged being of white, see-through pixel dust that floats, with a light in the chest that is the orb.

Only drawing, no windows (that is body.py). The pose comes from the rig in pixel.py (where hips, hands and head are, how far he turns, how
open eyes and mouth are). Some 3,700 grains each belong to a place on him; every frame they are carried to where that place is now, drift a
little, and are laid down as light. Dust and glow take the colour of what he is doing. Turning into the orb, the same grains gather into it.
"""
from __future__ import annotations

import math

import numpy as np

from .pixel import CX, FLOOR, FORE, ORB_Y, UPPER, H, W, joint

# What he is doing, as a colour (red, green, blue). The orb uses the same ones (web/dot.js).
TINTS = {"": (150, 205, 255), "listen": (64, 150, 255), "think": (170, 120, 255), "type": (70, 225, 150), "talk": (40, 220, 235),
         "sing": (255, 120, 200), "ask": (255, 178, 60), "error": (255, 90, 90), "sleep": (105, 120, 200),
         "guard": (255, 96, 40), "scared": (235, 232, 150), "care": (120, 235, 190), "calm": (190, 170, 255)}
# What a move looks like in light, beside him
FX = {"guard": "shield", "fight": "bolts", "spin": "swirl", "loop": "trail", "magic": "burst", "celebrate": "burst", "meditate": "aura", "sweep": "sweep", "inspect": "lens",
      "sway": "notes", "clap": "burst", "flex": "aura"}
HOVER = 5.0                   # cells between him and the floor

_r = np.random.default_rng(11)


def _u(n):
    return _r.random(n).astype(np.float32)


def _disc(n):
    a, r = _u(n) * 2 * np.pi, np.sqrt(_u(n))
    return np.cos(a) * r, np.sin(a) * r


class Spirit:
    N = {"head": 520, "body": 620, "robe": 900, "arm": 230, "wing": 640, "halo": 120, "motes": 80}

    def __init__(self):
        n = self.N
        self.head, self.hair = _disc(n["head"]), _u(n["head"])
        self.body = _u(n["body"]) * 2 - 1, _u(n["body"])
        self.robe = _u(n["robe"]) * 2 - 1, _u(n["robe"]) ** 0.85
        self.arms = [(_u(n["arm"]), _u(n["arm"]) * 2 - 1) for _ in range(2)]
        self.wings = []
        for _ in range(2):
            u, v = _u(n["wing"]), _u(n["wing"]) ** 0.8
            feather = (np.floor(u * 9) + 0.5) / 9                            # nine feathers, denser along their middles
            self.wings.append((feather + (u - feather) * (0.75 - 0.45 * v), v))
        self.halo = np.linspace(0, 2 * np.pi, n["halo"], endpoint=False, dtype=np.float32)
        self.motes = _u(n["motes"]), _u(n["motes"]), _u(n["motes"])
        total = n["head"] + n["body"] + n["robe"] + 2 * n["arm"] + 2 * n["wing"] + n["halo"] + n["motes"]
        self.phase, self.pace, self.size = _u(total) * 6.283, 0.6 + _u(total) * 1.6, _u(total)
        k = np.arange(total)
        a = k * 2.39996
        self.orb = (np.sqrt((k + 0.5) / total) * np.cos(a)).astype(np.float32), (np.sqrt((k + 0.5) / total) * np.sin(a)).astype(np.float32)
        self.total = total

    # ── where every grain is ──
    def place(self, p: dict, t: float, spread: float = 0.62, wind: float = 0.0):
        """(x, y, light, how much of the tint) of every grain, in cells; and where the face and the chest are."""
        yaw, turn = p["yaw"], abs(p["yaw"])
        low = max(0.0, min(1.0, (p["hip"] - 5) / 20.5))                       # 1 upright, 0 sitting on the floor
        bob = math.sin(t * 1.15) * 1.5 * (0.35 + 0.65 * low)
        bx, by = CX + p["x"], FLOOR - p["air"] - HOVER * (0.3 + 0.7 * low) - bob
        hx, hy = bx, by - p["hip"]
        up = 19.5 + p["breath"] * 0.8
        sx, sy = hx + math.sin(p["lean"]) * up, hy - math.cos(p["lean"]) * up
        X, Y, L, K = [], [], [], []

        def add(x, y, light, tint):
            X.append(x)
            Y.append(y)
            L.append(np.broadcast_to(np.asarray(light, np.float32), x.shape))
            K.append(np.broadcast_to(np.asarray(tint, np.float32), x.shape))

        # wings, behind him
        flap = math.sin(t * 1.15 - 0.7) * 0.10
        for i, side in enumerate((-1, 1)):
            u, v = self.wings[i]
            open_ = (spread + flap) * (1 - 0.45 * turn if side * yaw >= 0 else 1 - 0.15 * turn)
            q = 1 - u
            x = 2 * q * u * 17 + u * u * 37
            y = q * q * 4 + 2 * q * u * (-10 - 17 * spread) + u * u * (2 - 17 * spread)
            long = (12 + 21 * np.sin(np.pi * (0.2 + 0.62 * u))) * (1 - 0.1 * spread)
            x = 2.5 + (x + v * long * (0.06 + 0.42 * u * spread)) * open_
            y = y + v * long * (1.05 - 0.2 * u * spread)
            add(sx + side * x, sy + 3 + y, 1.25 * (1 - v) ** 0.8 + 0.22, 0.12 + 0.75 * v)

        # the robe: no legs, it thins out into dust
        s, v = self.robe
        long = max(9.0, p["hip"] + 1)
        half = (4.7 + 8.5 * v ** 1.4 + 5.5 * (1 - low) * v) * (1 - 0.25 * turn)
        sway = (np.sin(t * 1.5 + v * 3.4 + s * 0.8) * 1.5 - wind * 7 * v) * v
        folds = 0.62 + 0.38 * np.cos(s * 9.5 + np.sin(t * 0.7) * 0.4)
        add(hx + s * half + sway, hy - 1 + v * long, (1 - v) ** 0.75 * folds, 0.15 + 0.75 * v)

        # the body
        s, v = self.body
        half = (8.0 - 3.1 * np.sin(np.pi * np.clip(v, 0, 1) * 0.62) - 5.5 * np.clip(0.1 - v, 0, 1) * 5) * (1 - 0.32 * turn)
        add(sx + (hx - sx) * v + s * half, sy + (hy - sy) * v + 0.5, 0.75 + 0.3 * (1 - s * s), 0.10 + 0.25 * np.abs(s))

        # arms in wide sleeves
        lift = p["lift"] * 2.2
        wide = 7.2 * (1 - 0.62 * turn)
        hands = []
        for i, side in enumerate((-1, 1)):
            n = "lr"[i]
            jx, jy = sx + side * wide, sy + 2.2 - lift
            ex, ey, wx, wy = joint(jx, jy, jx + p[n + "x"], jy + p[n + "y"], UPPER, FORE, p[n + "b"])
            hands.append((wx, wy))
            u, s = self.arms[i]
            a = np.clip(u * 2, 0, 1)
            b = np.clip(u * 2 - 1, 0, 1)
            x, y = jx + (ex - jx) * a + (wx - ex) * b, jy + (ey - jy) * a + (wy - ey) * b
            d = math.hypot(wx - jx, wy - jy) or 1
            r = 2.1 + 1.5 * b * (u < 0.9) - 0.5 * (u >= 0.9)
            add(x - (wy - jy) / d * s * r, y + (wx - jx) / d * s * r + b * (u < 0.9) * np.abs(s) * 1.6, 0.8 + 0.25 * (u > 0.9), 0.15 + 0.35 * b)

        # the head: face, and hair of slightly deeper light
        tilt = p["head"]
        fx, fy = sx + yaw * 1.6 + math.sin(tilt) * 5, sy - 9.2 + p["nod"] * 2.0
        ux, uy = self.head
        y = uy * 7.7
        narrow = 1 - 0.40 * np.clip(uy, 0, 1) ** 1.6                           # a jaw, not an egg
        hair = (uy < -0.40 + 0.16 * np.abs(ux + 0.25) - 0.10 * np.cos(ux * 9)) | ((np.abs(ux) > 0.78) & (uy < 0.15))
        lock = hair * (0.8 + 0.9 * self.hair)
        add(fx + ux * (5.9 * narrow + lock * 0.7) - np.sin(tilt) * y, fy + y - lock * (uy < 0) * 1.1, np.where(hair, 0.95 * self.hair + 0.35, 1.0), np.where(hair, 0.95, 0.03))

        # the halo turns; motes rise around him
        a = self.halo + t * 0.5
        add(fx + np.cos(a) * 7.6, fy - 12.2 + np.sin(a) * 1.9 + math.sin(t * 1.15 - 0.5) * 0.5, 0.85 + 0.45 * np.sin(a * 2 - t * 1.6), 0.55)
        a, b, c = self.motes
        rise = (b + t * (0.02 + 0.045 * c)) % 1
        add(bx + (a - 0.5) * 58 + np.sin(t * 0.8 + c * 6) * 2.5 - wind * 6, by - rise * 66, np.sin(np.pi * rise) * (0.35 + 0.65 * c), 0.8)

        x, y = np.concatenate(X), np.concatenate(Y)
        drift = 0.30 + 0.35 * np.concatenate(K)
        x = x + np.sin(t * self.pace + self.phase) * drift
        y = y + np.cos(t * self.pace * 0.8 + self.phase * 1.7) * drift
        light = np.concatenate(L) * (0.82 + 0.28 * np.sin(t * self.pace * 1.9 + self.phase * 3))
        return x, y, light, np.concatenate(K), {"face": (fx, fy), "chest": ((sx * 0.72 + hx * 0.28) + yaw * 2.2, sy * 0.72 + hy * 0.28), "hands": hands}

    # ── light ──
    def _lay(self, x, y, light, k, px: int, tint, body: float = 1.0) -> np.ndarray:
        """Grains to a picture: float layers (blue, green, red, alpha), multiplied by the alpha."""
        import cv2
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
        x0, x1 = max(0, int(x - rx * 2 - 2)), min(out.shape[1], int(x + rx * 2 + 3))
        y0, y1 = max(0, int(y - ry * 2 - 2)), min(out.shape[0], int(y + ry * 2 + 3))
        if x0 >= x1 or y0 >= y1:
            return
        yy, xx = np.mgrid[y0:y1, x0:x1]
        d = np.sqrt(((xx + 0.5 - x) / rx) ** 2 + ((yy + 0.5 - y) / ry) ** 2)
        a = (np.clip((1 + soft - d) / (2 * soft), 0, 1) * alpha)[..., None]
        b = out[y0:y1, x0:x1]
        b[..., :3] = b[..., :3] * (1 - a) + np.array(colour[::-1], np.float32) * a
        b[..., 3:] = b[..., 3:] * (1 - a) + 255 * a

    def _face(self, out, p: dict, at: dict, px: int, tint, t: float, level: float, beat: float = 1.0):
        fx, fy = at["face"]
        yaw, turn = p["yaw"], abs(p["yaw"])
        deep = tuple(c * 0.42 for c in tint)
        m, gx, gy = yaw * 3.0, max(-1, min(1, p["ex"])) * 0.55, max(-1, min(1, p["ey"])) * 0.5
        shut = min(1.0, max(0.0, p["lid"]))
        for side in (-1, 1):
            if turn > 0.72 and side * yaw < 0:
                continue
            x, y = fx + m + side * 2.35 * (1 - 0.35 * turn) + gx, fy + 0.6 + gy
            self._blob(out, px, x, y, 0.95, max(0.2, 1.0 * (1 - shut)), deep, 0.95, 0.45)
            if shut < 0.5:
                self._blob(out, px, x + 0.3, y - 0.35, 0.28, 0.28, (255, 255, 255), 0.95, 0.5)
            if abs(p["brow"]) > 0.3:
                self._blob(out, px, x - gx, y - gy - 2.7 - max(0, p["brow"]) * 0.7, 1.4, 0.24, deep, 0.6)
        mx, my, open_ = fx + m * 1.05, fy + 4.0, p["mouth"]
        if open_ > 0.12:
            self._blob(out, px, mx, my, 1.15 + 0.4 * max(0, p["smile"]), 0.35 + 0.95 * min(1, open_), deep, 0.85, 0.4)
        else:
            for i in range(-2, 3):
                self._blob(out, px, mx + i * 0.62, my - (i / 2) ** 2 * p["smile"] * 0.8, 0.45, 0.26, deep, 0.7, 0.5)
        x, y = at["chest"]                                                   # the light in his chest: the orb
        r = (1.75 + 0.25 * math.sin(t * 2.0) + 1.6 * min(1, level)) * beat
        self._blob(out, px, x, y, r * 2.1, r * 2.1, tint, 0.45, 0.9)
        self._blob(out, px, x, y, r, r, tint, 0.95, 0.6)
        self._blob(out, px, x - 0.25 * r, y - 0.3 * r, r * 0.45, r * 0.45, (255, 255, 255), 0.95, 0.7)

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
        colour = np.array(colour[::-1], np.float32)
        x, y, light = (np.asarray(v, np.float32).ravel() for v in np.broadcast_arrays(x, y, light))
        for i in range(size):
            for j in range(size):
                xi, yi = (x * px).astype(np.int32) + i, (y * px).astype(np.int32) + j
                ok = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h) & (light > 0.03)
                a = np.clip(light[ok], 0, 1)[:, None]
                at = yi[ok], xi[ok]
                out[at] = np.concatenate([out[at][:, :3] * (1 - a) + colour * a, out[at][:, 3:] * (1 - a) + 255 * a], 1)

    def _light(self, out, name: str, at: dict, px: int, tint, t: float, aim: tuple = (1.0, 0.0)):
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
                x, y = cx + (18 + 4 * math.sin(k * 7 + i)) * (1 if i % 2 else -1), cy + 4 - 34 * k
                self._blob(out, px, x, y, 1.3, 1.0, white, math.sin(math.pi * k) * 0.95, 0.4)
                self._dots(out, px, np.full(12, x + 1.1), y - np.linspace(0, 5, 12), math.sin(math.pi * k), white)

    @staticmethod
    def _done(out) -> np.ndarray:
        out[out[..., 3] < 7] = 0                                              # (the faintest light must not catch the mouse)
        return np.clip(out, 0, 255).astype(np.uint8)

    # ── pictures ──
    def draw(self, p: dict, t: float, px: int, tint, spread: float = 0.62, wind: float = 0.0, level: float = 0.0, screen: bool = False,
             light_as: str = "", since: float = 0.0, aim: tuple = (1.0, 0.0)) -> np.ndarray:
        """Him, now: blue, green, red, alpha, multiplied by the alpha as Windows wants it."""
        x, y, light, k, at = self.place(p, t, spread, wind)
        out = self._lay(x, y, light, k, px, tint)
        self._face(out, p, at, px, tint, t, level)
        if screen:
            self._screen(out, p, at, px, tint, t)
        if light_as:
            self._light(out, light_as, at, px, tint, since, aim)
        return self._done(out)

    def folding(self, p: dict, t: float, k: float, px: int, tint, radius: float = 9.5) -> np.ndarray:
        """Between the orb (k = 0) and him (k = 1): every grain flies to its own place."""
        x, y, light, hue, at = self.place(p, t)
        late = self.size * 0.4
        e = np.clip(k * 1.4 - late, 0, 1)
        e = e * e * (3 - 2 * e)
        swirl = np.sin(np.pi * e) * 9
        ox, oy = CX + self.orb[0] * radius, ORB_Y + self.orb[1] * radius
        x = ox + (x - ox) * e + swirl * np.cos(self.phase + k * 5)
        y = oy + (y - oy) * e + swirl * np.sin(self.phase + k * 5)
        out = self._lay(x, y, light * e + 0.8 * (1 - e), hue * e + 0.75 * (1 - e), px, tint)
        if k > 0.85:
            self._face(out, p, at, px, tint, t, 0.0, (k - 0.85) / 0.15)
        return self._done(out)
