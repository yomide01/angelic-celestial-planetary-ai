"""The pixel man: how Junior's body looks and moves. Only drawing here, no windows (that is body.py), so it can be rendered to a picture.

He is a rig, not a set of pictures: a pose is some thirty numbers (where the hips, hands and feet are, how far the head turns, how open
the eyes and mouth are) and `draw` paints it, part by part, on a grid of 88 x 84 cells. `Actor` moves the numbers: a posture (stand,
walk, sit...), a gesture on top of it (wave, think, type...), a gaze and a face, blended, so no two moments have to look the same.
When nothing changes it says so, and nothing is drawn.
"""
from __future__ import annotations

import math

import numpy as np

W, H = 88, 84                 # cells; his feet stand at (CX, FLOOR)
CX, FLOOR = 44, 81
ORB_Y = FLOOR - 32            # where the orb floats when he folds into it

COLOURS = {                   # neutral clothes, one green (the panel's accent)
    "none": (0, 0, 0, 0), "rim": (250, 250, 246, 120), "line": (24, 25, 26, 255),
    "skin": (156, 101, 68, 255), "skin+": (184, 126, 88, 255), "skin-": (117, 72, 48, 255),
    "hair": (33, 28, 27, 255), "hair+": (66, 56, 52, 255), "beard": (62, 41, 32, 255),
    "coat": (31, 112, 91, 255), "coat+": (62, 150, 124, 255), "coat-": (20, 77, 63, 255),
    "tee": (240, 238, 230, 255), "tee-": (203, 200, 190, 255),
    "leg": (62, 67, 75, 255), "leg+": (86, 92, 102, 255), "leg-": (43, 47, 53, 255),
    "shoe": (238, 237, 230, 255), "shoe-": (178, 177, 169, 255),
    "white": (252, 252, 248, 255), "pupil": (30, 21, 18, 255), "mouth": (84, 28, 28, 255), "lip": (112, 58, 46, 255), "tooth": (250, 246, 238, 255),
    "metal": (190, 194, 197, 255), "metal-": (128, 133, 137, 255), "glow": (107, 191, 166, 255),
}
IX = {n: i for i, n in enumerate(COLOURS)}
_rgba = np.array([*COLOURS.values()] + [(0, 0, 0, 0)] * (256 - len(COLOURS)), dtype=np.float32)
LUT = np.zeros((256, 4), np.uint8)                      # blue, green, red, alpha; multiplied by the alpha, as Windows wants it
LUT[:, :3] = (_rgba[:, 2::-1] * _rgba[:, 3:4] / 255).round()
LUT[:, 3] = _rgba[:, 3]

THIGH, SHIN, UPPER, FORE = 12.0, 11.5, 9.0, 9.0
YY, XX = np.mgrid[0:H, 0:W].astype(np.float32)

REST = {
    "x": 0.0, "hip": 25.5, "air": 0.0, "lean": 0.0, "yaw": 0.0, "head": 0.0, "nod": 0.0, "breath": 0.0, "lift": 0.0,
    "ex": 0.0, "ey": 0.0, "lid": 0.0, "brow": 0.0, "smile": 0.25, "mouth": 0.0,
    "lx": -2.5, "ly": 16.8, "lb": -0.55, "rx": 2.5, "ry": 16.8, "rb": 0.55,           # hands, seen from their shoulders; how the elbow bends
    "lfx": -4.6, "lfy": 0.0, "lk": -0.12, "rfx": 4.6, "rfy": 0.0, "rk": 0.12,             # feet on the floor; how the knee bends
    "cross": 0.0, "book": 0.0, "z": 0.0,
}
KEYS = list(REST)


# ── painting ──
class Canvas:
    def __init__(self):
        self.a = np.zeros((H, W), np.uint8)

    def _box(self, x0, y0, x1, y1):
        return slice(max(0, int(y0)), min(H, int(y1) + 2)), slice(max(0, int(x0)), min(W, int(x1) + 2))

    def bone(self, x0, y0, x1, y1, r0, r1, c, over: bool = False):
        """A limb: a line with a thickness at each end. over: only on top of what is painted already (an inner outline)."""
        r = max(r0, r1) + 1
        b = self._box(min(x0, x1) - r, min(y0, y1) - r, max(x0, x1) + r, max(y0, y1) + r)
        X, Y, dx, dy = XX[b], YY[b], x1 - x0, y1 - y0
        t = np.clip(((X - x0) * dx + (Y - y0) * dy) / (dx * dx + dy * dy + 1e-6), 0, 1)
        rr = r0 + (r1 - r0) * t
        m = (X - x0 - t * dx) ** 2 + (Y - y0 - t * dy) ** 2 <= rr * rr
        a = self.a[b]
        a[m & (a > 0) if over else m] = IX[c]

    def limb(self, pts: list, radii: list, base: str, lit: str):
        """An arm or a leg: bones joined to one shape, with an outline over what lies behind it and light from the upper left."""
        done = []
        for (x0, y0), (x1, y1), r0, r1 in zip(pts, pts[1:], radii, radii[1:]):
            r = max(r0, r1) + 1
            b = self._box(min(x0, x1) - r, min(y0, y1) - r, max(x0, x1) + r, max(y0, y1) + r)
            dx, dy = x1 - x0, y1 - y0
            X, Y = XX[b] - x0, YY[b] - y0
            t = np.clip((X * dx + Y * dy) / (dx * dx + dy * dy + 1e-6), 0, 1)
            X, Y = X - t * dx, Y - t * dy
            done.append((self.a[b], np.sqrt(X * X + Y * Y) - r0 - (r1 - r0) * t, X + 0.5 * Y))
        for a, d, _ in done:
            a[(d <= 0.95) & (a > 0)] = IX["line"]
        for a, d, _ in done:
            a[d <= 0] = IX[base]
        if lit != base:
            for a, d, side in done:
                a[(d <= -0.8) & (side < -0.1)] = IX[lit]

    def row(self, y, x0, x1, c):
        y, x0, x1 = int(round(y)), int(round(x0)), int(round(x1))
        if 0 <= y < H and x1 >= x0:
            self.a[y, max(0, x0):min(W, x1 + 1)] = IX[c]

    def dot(self, x, y, c, w: int = 1, h: int = 1):
        x, y = int(round(x)), int(round(y))
        self.a[max(0, y):max(0, y + h), max(0, x):max(0, x + w)] = IX[c]


def joint(x0, y0, x1, y1, a, b, bend):
    """Where the elbow or knee is, for a limb of two bones that reaches from one point to the other."""
    dx, dy = x1 - x0, y1 - y0
    d = math.hypot(dx, dy) or 1e-6
    if d > a + b - 0.01:
        k = (a + b - 0.01) / d
        dx, dy, d = dx * k, dy * k, a + b - 0.01
    along = (a * a - b * b + d * d) / (2 * d)
    off = math.sqrt(max(0.0, a * a - along * along)) * bend
    ux, uy = dx / d, dy / d
    return x0 + ux * along + uy * off, y0 + uy * along - ux * off, x0 + dx, y0 + dy


SKULL = (4, 5.2, 6, 6.4, 6.6, 6.6, 6.6, 6.6, 6.6, 6.5, 6.3, 6, 5.4, 4.4, 2.8)       # half the head's width, from the top down


def draw(p: dict) -> np.ndarray:
    """One picture of him: a grid of colour numbers."""
    c = Canvas()
    yaw, turn = p["yaw"], abs(p["yaw"])
    side = 1 if yaw >= 0 else -1
    bx, by = CX + p["x"], FLOOR - p["air"]
    hx, hy = bx, by - p["hip"]
    up = 19.5 + p["breath"] * 0.8
    sx, sy = hx + math.sin(p["lean"]) * up, hy - math.cos(p["lean"]) * up         # the middle of the shoulders
    wide, hips = 7.4 * (1 - 0.62 * turn), 3.6 * (1 - 0.72 * turn)
    lift = p["lift"] * 2.2

    def leg(s: str, off: float, far: bool):
        jx, jy = hx + off, hy
        kx, ky, ax, ay = joint(jx, jy, bx + p[s + "fx"], by - p[s + "fy"] - 2.6, THIGH, SHIN, p[s + "k"])
        if p["cross"]:                                    # legs crossed on the floor: the knees point out to the sides
            kx, ky = kx + (bx + (12.5 if off > 0 else -12.5) - kx) * p["cross"], ky + (by - 4.2 - ky) * p["cross"]
        ky, ay = min(ky, FLOOR - 2.5), min(ay, FLOOR - 2.2)
        c.limb([(jx, jy), (kx, ky), (ax, ay)], [3.35, 2.95, 2.3], "leg-" if far else "leg", "leg-" if far else "leg+")
        point = 2.6 * yaw + (0.9 * (1 if off > 0 else -1)) * (1 - turn)
        c.bone(ax - 0.6 * point / 2.6, ay + 1.3, ax + point, ay + 1.5, 1.9, 1.7, "shoe-" if far else "shoe")
        c.row(ay + 3, ax - 1.6 + min(0, point), ax + 1.6 + max(0, point), "shoe-")

    def arm(s: str, off: float, far: bool):
        jx, jy = sx + off, sy + 2.4 - lift
        ex, ey, wx, wy = joint(jx, jy, jx + p[s + "x"], jy + p[s + "y"], UPPER, FORE, p[s + "b"])
        c.limb([(jx, jy), (ex, ey), (wx, wy)], [2.75, 2.35, 1.95], "coat-" if far else "coat", "coat-" if far else "coat+")
        d = math.hypot(wx - ex, wy - ey) or 1
        gx, gy = wx + (wx - ex) / d * 1.9, wy + (wy - ey) / d * 1.9
        c.bone(gx, gy, gx, gy, 2.75, 2.75, "line", True)
        c.bone(gx, gy, gx, gy, 2.05, 2.05, "skin-" if far else "skin")
        if not far:
            c.dot(gx - 1, gy - 1, "skin+", 2, 1)

    near, far = ("l", "r") if side > 0 else ("r", "l")
    offs = {"l": -1, "r": 1}
    if turn > 0.35:                                       # in profile one arm is behind him
        arm(far, offs[far] * wide, True)
    seated = p["hip"] < 14                               # sitting, his legs are in front of him

    def legs():
        for s in (far, near):
            leg(s, offs[s] * hips, turn > 0.35 and s == far)
    if not seated:
        legs()

    # body: an open jacket over a light shirt
    n = max(6, int(round(hy + 2 - sy)))
    mid = yaw * 3.2
    for i in range(n + 1):
        t = i / n
        x = sx + (hx - sx) * t
        half = (8.4 if t > 0.12 else 6.6 + 15 * t) - 2.0 * min(1, t * 1.5) + 0.7 * max(0, t - 0.6)
        half *= 1 - 0.34 * turn
        y = sy + i
        c.row(y, x - half, x + half, "coat")
        c.row(y, x + half * 0.55, x + half, "coat-")
        c.row(y, x - half, x - half + 0.6, "coat+")
        if t < 0.94:
            open_ = max(0.0, 2.3 - 1.0 * abs(t - 0.35) * 1.6) * (1 - 0.45 * turn)
            c.row(y, x + mid - open_, x + mid + open_, "tee")
            c.row(y, x + mid + open_, x + mid + open_, "tee-")
            c.row(y, x + mid - open_ - 1, x + mid - open_ - 1, "coat-")
            c.row(y, x + mid + open_ + 1, x + mid + open_ + 1, "coat-")
        else:
            c.row(y, x - half, x + half, "coat-")
    if p["lift"] or lift:
        for s in (-1, 1):
            c.bone(sx + s * wide, sy + 2 - lift, sx + s * wide * 0.5, sy + 1, 2.4, 2.0, "coat")

    if seated:
        legs()
    if p["book"] > 0.5:                                   # his own little laptop, seen from behind
        lx, ly = bx + yaw * 9, by - 9
        c.bone(lx - 6, ly + 3, lx + 6, ly + 3, 5.2, 5.2, "line", True)
        for i in range(8):
            c.row(ly + i, lx - 7, lx + 7, "metal")
        c.row(ly, lx - 7, lx + 7, "metal-")
        c.row(ly + 8, lx - 8, lx + 8, "metal-")
        c.dot(lx - 1, ly + 3, "glow", 2, 2)

    _head(c, p, sx + math.sin(p["lean"]) * 2, sy, yaw, turn, side)
    if turn <= 0.35:
        for s in ("l", "r"):
            arm(s, offs[s] * wide, False)
    else:
        arm(near, offs[near] * wide, False)

    a = c.a                                               # the outline, then a soft light rim: he reads on dark and on light
    for col, keep in (("line", 0), ("rim", 0)):
        m = a > 0
        g = np.zeros_like(m)
        g[1:] |= m[:-1]
        g[:-1] |= m[1:]
        g[:, 1:] |= m[:, :-1]
        g[:, :-1] |= m[:, 1:]
        a[g & ~m] = IX[col]
    if p["z"] > 0:                                        # asleep: small z's, one after the other
        for k in range(3):
            if p["z"] * 3 > k + 0.4:
                zx, zy, n = int(sx + 10 + k * 6), int(sy - 13 - k * 7), 4 + (k > 0)
                c.row(zy, zx, zx + n - 1, "glow")
                c.row(zy + n - 1, zx, zx + n - 1, "glow")
                for i in range(n):
                    c.dot(zx + n - 1 - i, zy + i, "glow")
    return a


def _head(c: Canvas, p: dict, nx: float, ny: float, yaw: float, turn: float, side: int):
    tilt = p["head"]
    c.bone(nx, ny + 1, nx + math.sin(tilt) * 3 + yaw, ny - 3, 2.6, 2.6, "skin-")
    x0, top = nx + yaw * 1.6 + math.sin(tilt) * 5, ny - 16.5 + p["nod"] * 2.2
    slope = math.tan(tilt)

    def at(row):                                          # the middle of the head at this row (a tilted head slides, row by row)
        return x0 + slope * (8 - row)
    for i, h in enumerate(SKULL):
        h = h * (1 - 0.06 * turn)
        y, x = top + i, at(i)
        c.row(y, x - h, x + h, "skin")
        c.row(y, x + h * 0.6, x + h, "skin-")
        c.row(y, x - h + 1, x - h * 0.45, "skin+" if 7 < i < 11 else "skin")
        back = 2.2 + 5.5 * turn                           # hair: short, faded at the sides, more of it when he turns away
        if i < 4:
            c.row(y, x - h, x + h, "hair")
            if i == 3 and turn < 0.3:                     # the hairline
                c.row(y, x - 4.6, x + 4.6, "skin-")
            if i in (1, 2):
                c.row(y, x - h * 0.6, x - h * 0.1, "hair+")
        elif i < 8:
            left, right = (back, 1.0) if yaw > 0.12 else (1.0, back) if yaw < -0.12 else (1.0, 1.0)
            cut = max(0, i - 6)
            c.row(y, x - h, x - h + left - cut - 1, "hair")
            c.row(y, x + h - right + cut + 1, x + h, "hair")
        if i > 9:                                         # a short beard along the jaw
            in_ = 1.4 if i < 13 else h
            c.row(y, x - h, x - h + in_, "beard")
            c.row(y, x + h - in_, x + h, "beard")
    # ears
    if turn < 0.8:
        for s in (-1, 1):
            if turn < 0.3 or s == -side:
                c.dot(at(8) + s * 7.2 if turn < 0.3 else at(8) - yaw * 2.6, top + 7, "skin" if turn < 0.3 and s < 0 else "skin-", 1 if turn < 0.3 else 2, 3)
    m = yaw * 3.4
    # eyes: whole cells on both sides of one middle, so they always look the same way
    lid, brow = p["lid"], p["brow"]
    mid, ey = int(round(at(7) + m)), int(round(top)) + 7
    look, high = max(-1.0, min(1.0, p["ex"])), int(round(max(-1.0, min(1.4, brow)) if brow > 0 else 0))
    for s in (-1, 1):
        if turn > 0.72 and s == -side:
            continue                                      # the far eye is round the corner
        w = 4 if turn < 0.3 else 3 if s == -side or turn < 0.6 else 2
        gap = 2 if turn < 0.3 else 1
        x = mid - gap - w + 1 if s < 0 else mid + gap
        c.row(ey - 2 - high, x, x + w - 1, "hair")
        if brow < -0.35:                                  # a frown pulls the inner ends down
            c.dot(x + (w - 1 if s < 0 else 0), ey - 1, "hair")
        if lid > 0.7:
            c.row(ey + 1, x, x + w - 1, "hair")
            continue
        low = lid > 0.3 or p["ey"] > 0.45                 # half closed, or looking down
        c.row(ey - 1 + low, x, x + w - 1, "skin-")
        c.dot(x, ey + low, "white", w, 2 - low)
        c.dot(x + (int(round((w - 2) / 2 * (1 + look) - 0.01)) if w > 2 else look > 0), ey + low, "pupil", 2 if w > 2 else 1, 2 - low)
        if p["ey"] < -0.45 and not low:                   # looking up: white under the pupil
            c.dot(x, ey + 1, "white", w, 1)
    c.dot(at(9) + m * 1.45 - (yaw < 0), top + 8, "skin-", 1 + (turn < 0.3), 1)
    c.dot(at(9) + m * 1.45 - (0.6 if turn < 0.3 else 0.4 * side), top + 9, "skin-", 2, 1)
    if turn > 0.72:                                       # a nose in profile
        c.dot(at(9) + side * 7, top + 8, "skin", 1, 2)
    # mouth
    mx, my, op, sm = int(round(at(11) + m)), int(round(top)) + 12, p["mouth"], p["smile"]
    half = 2 if turn < 0.6 else 1
    if op > 0.12:
        rows = 1 if op < 0.4 else 2 if op < 0.8 else 3
        half -= rows == 3 and sm < 0.3 and half > 1
        for i in range(rows):
            c.row(my - 1 + i, mx - half, mx + half, "mouth")
        if rows > 1 and half > 1:
            c.row(my - 1, mx - half + 1, mx + half - 1, "tooth")
    elif sm > 0.12:
        half = half if sm > 0.5 else 1
        c.row(my, mx - half, mx + half, "tooth" if sm > 0.85 else "mouth")
        c.dot(mx - half - 1, my - 1, "mouth")
        c.dot(mx + half + 1, my - 1, "mouth")
    elif sm > -0.3:
        c.row(my, mx - half, mx + half, "mouth")
    else:
        c.row(my - 1, mx - 1, mx + 1, "mouth")
        c.dot(mx - 2, my, "mouth")
        c.dot(mx + 2, my, "mouth")


# ── from him to the orb and back ──
_n = np.arange(4096)
_orb_x, _orb_y = np.sqrt(_n / 4096) * np.cos(_n * 2.39996), np.sqrt(_n / 4096) * np.sin(_n * 2.39996)


def orb_colours(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """The orb in the same cells: teal glass, lit from the upper left. x, y from -1 to 1."""
    light = np.clip(1.05 - np.hypot(x + 0.35, y + 0.42) * 0.72, 0, 1)[:, None]
    out = np.zeros((len(x), 4), np.float32)
    out[:, 2::-1] = np.array([22, 70, 72], np.float32) * (1 - light) + np.array([150, 236, 208], np.float32) * light
    out[:, 3] = 255
    return out


def folding(cells: np.ndarray, t: float, radius: float = 10.5) -> np.ndarray:
    """Between the orb (t = 0) and him (t = 1): every cell of him travels to its own place in the orb. Returns BGRA pictures cells."""
    out = np.zeros((H, W, 4), np.uint8)
    ys, xs = np.nonzero(cells)
    if not len(xs):
        return out
    k = (np.arange(len(xs)) * 4096 // len(xs))
    order = np.argsort(xs.astype(np.int32) * 3 + ys)      # neighbours stay near each other
    ox, oy = np.empty(len(xs)), np.empty(len(xs))
    ox[order], oy[order] = _orb_x[k], _orb_y[k]
    start = (FLOOR - ys) / H * 0.45                       # his feet arrive first
    e = np.clip((t * 1.45 - start) / 1.0, 0, 1)
    e = e * e * (3 - 2 * e)
    swirl = (1 - e) * e * 9
    x = CX + ox * radius + (xs - CX - ox * radius) * e + swirl * np.cos(oy * 5)
    y = ORB_Y + oy * radius + (ys - ORB_Y - oy * radius) * e + swirl * np.sin(ox * 5)
    col = orb_colours(ox, oy) * (1 - e[:, None]) + LUT[cells[ys, xs]] * e[:, None]
    xi, yi = np.clip(np.rint(x), 0, W - 1).astype(int), np.clip(np.rint(y), 0, H - 1).astype(int)
    out[yi, xi] = col.astype(np.uint8)
    return out


def scaled(bgra: np.ndarray, px: int) -> np.ndarray:
    return np.repeat(np.repeat(bgra, px, axis=0), px, axis=1)


# ── moving ──
class Actor:
    """What he is doing, as numbers that glide towards where they should be."""
    LEGS = ("lfx", "lfy", "rfx", "rfy")

    def __init__(self):
        self.p = dict(REST)
        self.posture, self.gesture, self.face = "stand", "", ""
        self.t = self.t_posture = self.t_gesture = self.t_face = 0.0
        self.dir = 1                       # which way he walks or looks
        self.gaze = (0.0, 0.0)             # -1..1 to the right, -1..1 down
        self.aim = (1.0, 0.0)              # where he points
        self.phase = 0.0                   # of the walk, in steps
        self.pace = 0.0                    # cells a second
        self.level, self.voice = 0.0, 0.0  # how loud the speech is right now
        self.mood, self.energy = 0.6, 0.7
        self.beat, self.beat_at = 0, -9.0  # the hands' beats when he talks
        self.blink_at, self.breath_at, self.breath = 2.5, 1.0, 0.0
        self.blinks = 0
        self.landed = -9.0

    def set(self, posture: str | None = None, gesture: str | None = None, face: str | None = None):
        if posture is not None and posture != self.posture:
            self.posture, self.t_posture = posture, self.t
        if gesture is not None and gesture != self.gesture:
            self.gesture, self.t_gesture = gesture, self.t
        if face is not None and face != self.face:
            self.face, self.t_face = face, self.t

    # ── where everything should be now ──
    def target(self) -> tuple[dict, float]:
        """(the pose to glide to, how briskly)"""
        g, t, gt = dict(REST), self.t - self.t_posture, self.t - self.t_gesture
        gx, gy = self.gaze
        speed = 11.0
        g.update(ex=gx * 1.3, ey=gy, yaw=max(-1, min(1, gx * 0.75)) if abs(gx) > 0.25 else 0.0, nod=gy * 0.45, breath=self.breath,
                 smile=(self.mood - 0.45) * 1.7, brow=-0.15 if self.mood < 0.35 else 0.0, lid=0.35 if self.energy < 0.3 else 0.0)
        g["head"] = 0.05 * gx
        tired = max(0.0, 0.45 - self.energy)
        g["lean"], g["hip"] = tired * 0.12 * self.dir, 25.5 - tired * 1.5
        fn = getattr(self, "_" + self.posture, None)
        if fn:
            speed = fn(g, t) or speed
        fn = getattr(self, "_g_" + self.gesture, None) if self.gesture else None
        if fn:
            speed = fn(g, gt) or speed
        ft = self.t - self.t_face
        if self.face == "smile":
            g.update(smile=1.0, brow=max(g["brow"], 0.35))
        elif self.face == "frown":
            g.update(smile=-0.7, brow=-0.8)
        elif self.face == "ask":
            g.update(brow=1.0, smile=max(0.2, g["smile"]))
        elif self.face == "surprise":
            g.update(brow=1.3, mouth=0.5 if ft < 0.8 else 0)
        since = self.t - self.landed
        if since < 0.35:                                    # knees take the landing
            g["hip"] -= 6 * math.sin(since / 0.35 * math.pi)
            speed = 22
        return g, speed

    def _walk(self, g, t):
        a, d = self.phase * math.pi, self.dir
        for s, ph in (("l", 0.0), ("r", math.pi)):
            w = a + ph
            g[s + "fx"] = d * 7.4 * math.cos(w)
            g[s + "fy"] = max(0.0, -math.sin(w)) * 4.6
            g[s + "k"] = d * 0.9
            g[s + "x"] = -d * 6.0 * math.cos(w) * 0.9
            g[s + "y"] = 15.6
            g[s + "b"] = -d * 0.7
        g["hip"] = 24.7 + 0.9 * abs(math.sin(a))
        g.update(yaw=0.85 * d, lean=0.07 * d, head=0.0, ex=0.7 * d, nod=0.0)
        return 26

    def _sit(self, g, t):
        turn = abs(self.gaze[0]) > 0.45 or self.gesture == "type"
        if turn:                                            # on the floor, one knee up, turned to what he looks at
            d = 1 if self.gaze[0] >= 0 else -1
            near, far = ("l", "r") if d > 0 else ("r", "l")
            g.update({"hip": 5.2, "lean": -0.16 * d, "yaw": 0.62 * d, near + "fx": 14.0 * d, near + "fy": 0.0, near + "k": 0.95 * d,
                      far + "fx": 17.0 * d, far + "fy": 0.0, far + "k": 0.55 * d,
                      near + "x": 8.0 * d, near + "y": 9.0, near + "b": -0.7 * d, far + "x": 9.0 * d, far + "y": 8.0, far + "b": -0.7 * d})
        else:                                               # legs crossed
            g.update(hip=5.4, cross=1.0, lfx=4.0, rfx=-4.0, rfy=0.4, lx=-3.8, ly=12.4, lb=-0.8, rx=3.8, ry=12.4, rb=0.8)
        return 8

    def _lean(self, g, t):
        d = self.dir                                        # against the edge of the screen, arms folded, one foot over the other
        g.update(lean=0.17 * d, x=1.0 * d, lfx=-3.0 if d > 0 else 1.5, rfx=-1.5 if d > 0 else 3.0, hip=25.0, head=-0.06 * d,
                 lx=9.5, ly=8.6, lb=-0.9, rx=-9.5, ry=7.4, rb=0.9)
        if d > 0:
            g.update(rfx=-6.5, rfy=0.0)
        else:
            g.update(lfx=6.5, lfy=0.0)
        return 8

    def _sleep(self, g, t):
        g.update(hip=5.4, cross=1.0, lfx=4.0, rfx=-4.0, lx=0.5, ly=13.0, lb=-0.9, rx=-0.5, ry=13.0, rb=0.9, lean=0.05, head=0.2, nod=1.5,
                 lid=1.0, smile=0.2, ex=0, ey=0, yaw=0.0, z=min(1.0, max(0.0, t - 1.5) / 4) if t < 9 else 1.0)
        return 5

    def _held(self, g, t):                                  # picked up with the mouse
        s = math.sin(self.t * 7)
        g.update(air=0, hip=25.5, lfx=-3.4 + s, lfy=1.5, rfx=3.4 + s, rfy=1.0, lx=-9, ly=-6, lb=0.8, rx=9, ry=-6, rb=-0.8, lk=-0.4, rk=0.4, brow=1.2, mouth=0.3, lean=0.05 * s)
        return 14

    def _fall(self, g, t):
        g.update(lfx=-5, lfy=3.5, lk=-0.9, rfx=5, rfy=2.5, rk=0.9, lx=-14, ly=-4, lb=0.4, rx=14, ry=-4, rb=-0.4, brow=1.3, mouth=0.6)
        return 18

    # ── gestures: on top of whatever posture he is in ──
    def _g_wave(self, g, t):
        w = math.sin(t * 9.5)
        g.update(rx=7.0 + 3.8 * w, ry=-12.0 - 0.8 * abs(w), rb=-0.8, smile=0.9, brow=0.6, head=0.09, yaw=g["yaw"] * 0.4)
        return 20

    def _g_think(self, g, t):
        g.update(rx=-5.0, ry=-2.2 + g["nod"] * 2, rb=1.0, lx=6.5, ly=9.4, lb=-0.8, head=0.12, brow=0.55, smile=0.05,
                 ex=g["ex"] * 0.5 + 0.6 * math.sin(t * 0.9), ey=-0.7)
        return 9

    def _g_type(self, g, t):
        k, d = self.t * 11, 1 if g["yaw"] >= 0 else -1
        on = math.sin(t * 1.3) > -0.55                      # he types in bursts and reads in between
        a, b = (math.sin(k), math.sin(k * 1.31 + 1)) if on else (0, 0)
        if self.posture == "sit":
            g.update(book=1.0, ey=0.7, nod=0.55, yaw=0.45 * d, ex=0.5 * d)
            g.update(lx=9 * d - 1.5 + 0.8 * a, ly=9.6 + 0.8 * a, lb=0.7 * d, rx=9 * d + 1.5 + 0.8 * b, ry=9.6 + 0.8 * b, rb=0.7 * d)
        else:                                               # in the air, as if on glass
            g.update(lx=4 + a, ly=8 + 1.6 * a, lb=-1.0, rx=-4 + b, ry=8 + 1.6 * b, rb=1.0, ey=0.6, nod=0.4)
        g["smile"] = min(g["smile"], 0.2)
        return 24

    def _g_point(self, g, t):
        x, y = self.aim
        n = math.hypot(x, y) or 1
        s, o = ("r", "l") if x >= 0 else ("l", "r")
        pulse = 1 + 0.06 * math.sin(t * 6) if t < 1.2 else 1
        g.update({s + "x": 17.6 * x / n * pulse, s + "y": 17.6 * y / n * pulse, s + "b": 0.1, "yaw": 0.4 * (1 if x >= 0 else -1), "brow": 0.6})
        return 13

    def _g_stretch(self, g, t):
        k = min(1.0, t / 0.7) if t < 2.2 else max(0.0, 1 - (t - 2.2) / 0.6)
        q = math.sin(t * 13) * 0.35 * k
        for f, v in (("lx", -1.5 + q), ("ly", -17.6), ("lb", 0.3), ("rx", 1.5 + q), ("ry", -17.6), ("rb", -0.3), ("lean", 0.10 * math.sin(t * 1.9)), ("nod", -1.0),
                     ("lid", 1.0), ("mouth", 0.3 if t < 2 else 0), ("hip", 26.4 if self.posture == "stand" else g["hip"])):
            g[f] += (v - g[f]) * k
        return 10

    def _g_yawn(self, g, t):
        k = math.sin(min(1.0, t / 2.3) * math.pi)
        g.update(mouth=1.0 if k > 0.45 else 0.0, lid=1.0 if k > 0.3 else 0.45, nod=-0.9 * k, brow=0.8 * k, smile=0.0,
                 rx=2.5 + (-7.5) * k, ry=16.8 + (-17.6) * k, rb=0.55 + 0.45 * k, lift=0.5 * k)
        return 10

    def _g_celebrate(self, g, t):
        hop = abs(math.sin(t * 5.2)) if t < 1.85 else 0.0
        g.update(lx=-8.5, ly=-15 - hop, lb=0.35, rx=8.5, ry=-15 - hop, rb=-0.35, smile=1.0, mouth=0.55 if hop > 0.3 else 0.0, brow=0.9)
        if self.posture == "stand":
            g.update(air=7.5 * hop, lfy=1.5 * hop, rfy=1.5 * hop, hip=25.5 - 2.6 * (hop < 0.25))
        return 24

    def _g_shrug(self, g, t):
        k = 1.0 if t < 1.4 else 0.0
        g["lift"] = 1.0 * k
        if k:
            g.update(lx=-11.0, ly=4.0, lb=1.0, rx=11.0, ry=4.0, rb=-1.0, head=0.16, brow=0.9, smile=-0.15)
        return 12

    def _g_nod(self, g, t):
        g["nod"] = 0.9 * max(0.0, math.sin(t * 10)) if t < 0.95 else 0.0
        g["smile"] = max(g["smile"], 0.4)
        return 18

    def _g_listen(self, g, t):
        g.update(rx=1.2, ry=-9.0, rb=-1.0, head=0.13, lean=g["lean"] + 0.05, brow=0.55 + 0.5 * min(1, self.voice * 2), smile=0.2, nod=0.3 * min(1, self.voice * 2))
        return 11

    def _g_sway(self, g, t):                                # to the music: weight from foot to foot, head on the beat
        b = t * 2 * math.pi * 0.95
        s = math.sin(b)
        g.update(x=2.2 * s, lean=0.09 * s, head=-0.12 * s, nod=0.55 * abs(math.cos(b)), hip=g["hip"] - 1.4 * abs(math.cos(b)), smile=max(0.6, g["smile"]),
                 lx=-1.5 + 2 * s, ly=8 - 2.4 * math.cos(b), lb=-0.95, rx=1.5 + 2 * s, ry=8 + 2.4 * math.cos(b), rb=0.95)
        if self.posture == "stand":
            g.update(lfy=max(0, s) * 1.6, rfy=max(0, -s) * 1.6)
        return 16

    def _g_talk(self, g, t):
        """The mouth is the speech itself; the hands move when the voice does."""
        v = self.voice
        if v > 0.42 and self.t - self.beat_at > 0.75:
            self.beat, self.beat_at = self.beat + 1, self.t
        out = max(0.0, 1 - (self.t - self.beat_at) / 1.3) if self.beat else 0.0
        g.update(mouth=min(1.0, v * 1.25) if v > 0.06 else 0.0, nod=g["nod"] + 0.35 * v, head=0.07 * math.sin(self.beat * 2.4), brow=0.5 * out,
                 smile=max(0.15, min(0.5, g["smile"])))
        hands = self.beat % 4
        for s, d, on in (("l", -1, hands in (1, 3)), ("r", 1, hands in (0, 2, 3) and self.beat > 0)):
            if on and out:
                g[s + "x"] += (d * 8.5 - g[s + "x"]) * out
                g[s + "y"] += (7.5 - 4 * v - g[s + "y"]) * out
                g[s + "b"] = -d * 0.95
        return 14

    def _g_ask(self, g, t):
        g.update(brow=1.0, head=0.12, rx=10.5, ry=4.0, rb=-0.95, smile=0.25)
        return 11

    # ── time ──
    def step(self, dt: float) -> bool:
        """Advance. True if the picture changed."""
        self.t += dt
        if self.posture == "walk":
            self.phase += self.pace * dt / 14.8             # two steps take him two stride lengths further: his feet don't slide
        self.voice += (self.level - self.voice) * min(1.0, dt * (26 if self.level > self.voice else 14))
        if self.t >= self.breath_at:
            self.breath = 0.0 if self.breath else 1.0
            self.breath_at = self.t + (2.4 if self.posture == "sleep" else 1.9 - 0.5 * self.energy)
        g, k = self.target()
        if self.t >= self.blink_at:                         # tired eyes close more often and for longer
            shut = 0.13 + 0.2 * max(0.0, 0.5 - self.energy)
            if self.t < self.blink_at + shut:
                g["lid"] = 1.0
            else:
                self.blinks += 1
                self.blink_at = self.t + 2.2 + 3.4 * self.energy + 1.7 * math.sin(self.blinks * 2.1)
        f = 1 - math.exp(-dt * k)
        quick = 1 - math.exp(-dt * 38)
        moved = False
        for n in KEYS:
            d = g[n] - self.p[n]
            if n in ("lid", "mouth", "book", "z"):
                step = d * quick if n != "book" else d
            else:
                step = d * (f if self.posture != "walk" or n not in self.LEGS else max(f, quick))
            if abs(d) > 0.02:
                moved = True
                self.p[n] += step
            else:
                self.p[n] = g[n]
        return moved

    def rests(self) -> float:
        """How many seconds nothing will change (0: he is moving)."""
        if self.posture in ("walk", "fall", "held") or self.gesture in ("wave", "type", "sway", "talk", "celebrate", "stretch", "yawn", "nod", "listen", "shrug", "think") \
                or self.t - self.landed < 0.4 or self.level or self.voice > 0.02 or self.posture == "sleep" and self.t - self.t_posture < 6:
            return 0.0
        if self.t - self.t_gesture < 1.3 or self.t - self.t_posture < 1.5 or self.t - self.t_face < 1.0:
            return 0.0
        return max(0.0, min(self.breath_at, self.blink_at if self.posture != "sleep" else 1e9) - self.t)
