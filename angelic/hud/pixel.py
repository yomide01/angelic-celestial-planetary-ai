"""How Angelic's figure moves. Only numbers here: what is drawn of them is in spirit.py, the window he is in is body.py.

He is a rig, not a set of pictures: a pose is some thirty numbers (where the hips and hands are, how far the head turns, how open
the eyes and mouth are). `Actor` moves the numbers: a posture (stand, walk, sit...), a gesture on top of it (wave, think, type...), a gaze
and a face, blended, so no two moments have to look the same.
"""
from __future__ import annotations

import math

from . import dances

W, H = 88, 84                 # cells; his feet stand at (CX, FLOOR)
CX, FLOOR = 44, 81
ORB_Y = FLOOR - 32            # where the orb floats when he folds into it

UPPER, FORE = 9.0, 9.0       # his arms

REST = {
    "x": 0.0, "hip": 25.5, "air": 0.0, "lean": 0.0, "yaw": 0.0, "head": 0.0, "nod": 0.0, "breath": 0.0, "lift": 0.0,
    "ex": 0.0, "ey": 0.0, "lid": 0.0, "brow": 0.0, "smile": 0.25, "mouth": 0.0,
    "lx": -2.5, "ly": 16.8, "lb": -0.55, "rx": 2.5, "ry": 16.8, "rb": 0.55,           # hands, seen from their shoulders; how the elbow bends
    "lfx": -4.6, "lfy": 0.0, "lk": -0.12, "rfx": 4.6, "rfy": 0.0, "rk": 0.12,             # feet on the floor; how the knee bends
    "cross": 0.0, "book": 0.0, "z": 0.0, "mic": 0.0,
}
KEYS = list(REST)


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
        self.song, self.beats = None, 0.0  # what he dances to: {"style", "bpm"}; where he is in it, in beats
        self.usual, self.hit_at = 0.0, -9.0
        self.wings = 0.62                  # how wide, while he dances
        self.flow = 0.0                    # how fast his body goes sideways: his robe and wings come after

    def _keep_time(self, dt: float):
        """The beat goes on by itself; a loud hit in the music near a beat pulls him towards it, so he doesn't drift off the song."""
        self.beats += dt * self.song["bpm"] / 60
        if self.level > self.usual * 1.35 + 0.05 and self.t - self.hit_at > 0.22:
            self.hit_at = self.t
            off = (self.beats + 0.5) % 1.0 - 0.5
            self.beats = max(0.0, self.beats - 0.14 * off)
        self.usual += (self.level - self.usual) * min(1.0, dt * 4)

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

    def _walk(self, g, t):                                  # he flies: tipped into the way he goes, arms swept back
        d, s = self.dir, math.sin(self.t * 3.1)
        g.update(lean=0.17 * d, yaw=0.78 * d, head=0.05 * d, ex=0.7 * d, nod=-0.1, hip=24.6,
                 lx=-7.5 * d - 1.2, ly=13.0 + s, lb=-0.6 * d, rx=-7.5 * d + 1.2, ry=14.2 - s, rb=-0.6 * d)
        return 9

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

    def _g_dance(self, g, t):                               # the song's own moves (dances.py), and his mouth is the singing
        song = self.song or {"style": "pop", "bpm": 104}
        dances.pose(g, song["style"], self.beats, self.voice, self.posture == "sit")
        g["mouth"] = min(1.0, self.voice * 1.5) if self.voice > 0.08 else 0.0
        hit = math.exp(-3.5 * (self.beats % 1.0))
        self.wings = 0.45 + 0.35 * min(1.0, self.voice * 1.4) + 0.22 * hit
        return 26

    def _g_guard(self, g, t):                               # arms wide in front of what is his
        g.update(lx=-16.5, ly=1.5 + math.sin(t * 5) * 0.7, lb=0.3, rx=16.5, ry=1.5 - math.sin(t * 5) * 0.7, rb=-0.3, brow=-1.0, smile=-0.55, lean=0.0, yaw=g["yaw"] * 0.4, hip=26.2)
        return 20

    def _g_fight(self, g, t):                               # a blow from one hand, then the other
        x, y = self.aim
        n, d = math.hypot(x, y) or 1, 1 if x >= 0 else -1
        k = t * 7.5
        a, b = max(0.0, math.sin(k)) ** 0.6, max(0.0, -math.sin(k)) ** 0.6
        for s, q in (("l", a), ("r", b)):
            g.update({s + "x": 4.5 * d + (13 * x / n) * q, s + "y": -1.5 + (15 * y / n) * q, s + "b": -0.9 * d * (1 - q)})
        g.update(brow=-1.2, smile=-0.5, mouth=0.35 if a > 0.8 or b > 0.8 else 0.0, yaw=0.55 * d, lean=0.10 * d + 0.05 * d * (a + b), x=1.5 * d * (a + b))
        return 30

    def _g_scared(self, g, t):                              # hands to the face, shaking all over
        j = math.sin(self.t * 43)
        g.update(x=0.7 * j, lx=-1.0, ly=-7.4 + 0.3 * j, lb=-1.0, rx=1.0, ry=-7.4 - 0.3 * j, rb=1.0, brow=1.4, smile=-0.6, mouth=0.75 if t < 1.4 else 0.35, hip=22.5, lift=1.0, head=0.02 * j)
        return 30

    def _g_hide(self, g, t):                                # hands before the eyes, and a peep between the fingers
        peep = 0.62 < (t * 0.45) % 1 < 0.86
        g.update(lx=4.6 - 4.2 * peep, ly=-8.8, lb=-1.0, rx=-4.6, ry=-8.8, rb=1.0, lid=0.0 if peep else 1.0, brow=1.0, smile=-0.2, nod=0.5, hip=21.5, lift=0.8, x=0.35 * math.sin(self.t * 31))
        return 16

    def _g_spin(self, g, t):
        g.update(yaw=math.cos(t * 8.5), ex=0.0, lx=-13.0, ly=-2.0, lb=0.4, rx=13.0, ry=-2.0, rb=-0.4, smile=0.9, brow=0.4)
        return 24

    def _g_loop(self, g, t):
        g.update(lx=-15.0, ly=-5.0, lb=0.2, rx=15.0, ry=-5.0, rb=-0.2, smile=1.0, brow=0.7, mouth=0.4 if t < 0.9 else 0.0, lean=0.30 * math.sin(t * 2.7) * self.dir)
        return 16

    def _g_bow(self, g, t):
        k = math.sin(min(1.0, t / 2.0) * math.pi)
        g.update(nod=2.2 * k, hip=25.5 - 5.5 * k, lean=0.16 * k, rx=2.5 - 7.0 * k, ry=16.8 - 8.0 * k, rb=0.9, lx=-2.5 - 12.0 * k, ly=16.8 - 8.0 * k, lb=-0.3, lid=0.9 * (k > 0.5), smile=0.6)
        return 12

    def _g_laugh(self, g, t):
        h = abs(math.sin(t * 9))
        g.update(mouth=0.5 + 0.4 * h, smile=1.0, brow=0.6, lid=0.75, nod=-0.4 + 0.7 * h, lift=0.6 * h, hip=25.5 - 0.9 * h, lx=2.0, ly=11.0, lb=-1.0, rx=-2.0, ry=11.0 - h, rb=1.0, lean=0.05 * math.sin(t * 3))
        return 22

    def _g_clap(self, g, t):
        k = abs(math.sin(t * 9))
        g.update(lx=6.6 - 6.5 * k, ly=5.0, lb=-1.0, rx=-6.6 + 6.5 * k, ry=5.0, rb=1.0, smile=1.0, brow=0.6, nod=0.2 * k)
        return 30

    def _g_salute(self, g, t):
        g.update(rx=-0.5, ry=-9.6, rb=-1.0, brow=0.2, smile=0.35, hip=26.3, lean=0.0) if t < 1.4 else None
        return 18

    def _g_flex(self, g, t):
        k = 0.8 + 0.2 * math.sin(t * 7)
        g.update(lx=-7.5, ly=-6.5 * k, lb=1.0, rx=7.5, ry=-6.5 * k, rb=-1.0, smile=0.9, brow=-0.4, hip=26.2, lift=0.5)
        return 18

    def _g_read(self, g, t):                                # his eyes go along the lines
        g.update(lx=5.0, ly=8.4, lb=-1.0, rx=-5.0, ry=8.4, rb=1.0, nod=0.6, ey=0.75, ex=0.85 * (2 * ((t * 0.55) % 1) - 1), smile=0.15)
        return 14

    def _g_meditate(self, g, t):
        g.update(hip=5.4, air=9.0 + 1.6 * math.sin(t * 1.4), cross=1.0, lx=-8.5, ly=11.5, lb=-0.7, rx=8.5, ry=11.5, rb=0.7, lid=1.0, smile=0.45, brow=0.3, yaw=0.0, nod=0.1)
        return 6

    def _g_magic(self, g, t):                               # one hand draws a circle of light
        a = t * 5
        g.update(rx=9.0 + 4.0 * math.cos(a), ry=-8.0 + 4.0 * math.sin(a), rb=-0.5, lx=-5.0, ly=9.0, lb=-1.0, smile=0.7, brow=0.7, ex=0.7, ey=-0.5, head=0.06)
        return 22

    def _g_sweep(self, g, t):                               # tidying up: both hands sweep from side to side
        s = math.sin(t * 3.6)
        g.update(lx=9.0 * s - 1.5, ly=12.0, lb=-0.8, rx=9.0 * s + 1.5, ry=11.0, rb=0.8, lean=0.10 * s, yaw=0.5 * s, nod=0.5, ey=0.7, ex=0.5 * s, smile=0.4)
        return 16

    def _g_inspect(self, g, t):                             # through a glass of light
        d = 1 if self.aim[0] >= 0 else -1
        s = "r" if d > 0 else "l"
        g.update({s + "x": 6.5 * d + 1.6 * math.sin(t * 1.3), s + "y": -5.5 + 1.2 * math.cos(t * 1.7), s + "b": -0.8 * d, "yaw": 0.55 * d, "brow": 0.8, "lean": 0.10 * d, "ex": 0.8 * d, "smile": 0.1})
        return 12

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
        if self.song and self.gesture == "dance":
            self._keep_time(dt)
        was = self.p["x"] + 14 * math.sin(self.p["lean"])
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
            if n in ("lid", "mouth", "book", "z", "mic"):
                step = d * quick if n != "book" else d
            else:
                step = d * (f if self.posture != "walk" or n not in self.LEGS else max(f, quick))
            if abs(d) > 0.02:
                moved = True
                self.p[n] += step
            else:
                self.p[n] = g[n]
        speed = (self.p["x"] + 14 * math.sin(self.p["lean"]) - was) / max(dt, 1e-3) / 45
        self.flow += (max(-1.0, min(1.0, speed)) - self.flow) * (1 - math.exp(-dt * 7))
        return moved

    def rests(self) -> float:
        """How many seconds nothing will change (0: he is moving)."""
        if self.posture in ("walk", "fall", "held") or self.gesture in ("wave", "type", "sway", "dance", "talk", "celebrate", "stretch", "yawn", "nod", "listen", "shrug", "think") \
                or self.t - self.landed < 0.4 or self.level or self.voice > 0.02 or self.posture == "sleep" and self.t - self.t_posture < 6:
            return 0.0
        if self.t - self.t_gesture < 1.3 or self.t - self.t_posture < 1.5 or self.t - self.t_face < 1.0:
            return 0.0
        return max(0.0, min(self.breath_at, self.blink_at if self.posture != "sleep" else 1e9) - self.t)
