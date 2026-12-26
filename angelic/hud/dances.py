"""How Angelic dances: every kind of music has its own moves, on the beat of the song.

A move is a function (g, b, e): the pose to change (pixel.REST's numbers), the beat he is at (2.5 = half way through the third beat) and how
hard the music goes (about 0.6 to 1.3). He changes the move every eight beats. He has no legs, so the hips, the dip of the body, the
shoulders, the head and the arms do the dancing; the robe and the wings follow by themselves (spirit.py).
Hands are measured from their shoulders: x to the right, y down (-18 is straight up, 17 hangs down).
"""
from __future__ import annotations

import math

PI = math.pi
BPM = {"pop": 104, "hiphop": 90, "trap": 70, "drill": 71, "phonk": 130, "afrobeats": 104, "amapiano": 112, "afro-amapiano": 111, "rnb": 74, "highlife": 116,
       "gospel": 82, "reggae": 76, "ballad": 70, "lullaby": 66, "beatbox": 100}


def _s(b: float) -> float:                                 # from side to side, one side a beat
    return math.sin(PI * b)


def _hit(b: float, sharp: float = 4.5) -> float:           # 1 on the beat, gone before the next
    return math.exp(-sharp * (b % 1.0))


def _dip(g, amount: float):
    g["hip"] -= amount


def _hips(g, s: float, far: float, e: float):              # the hips go one way and the shoulders stay: that is a hip swing
    g.update(x=far * s * e, lean=-0.045 * far * s * e, head=0.05 * far * s)


# ── afrobeats ──
def _legwork(g, b, e):
    s = math.sin(2 * PI * b)
    _hips(g, s, 2.3, e)
    _dip(g, 2.2 * e * _hit(b * 2, 3))
    g.update(lx=3.5, ly=5 + 4.2 * s * e, lb=-1.0, rx=-3.5, ry=5 - 4.2 * s * e, rb=1.0, nod=0.35 * _hit(b))
    if b % 8 > 6.6:                                        # and the arm is thrown out at the end
        g.update(rx=13.0, ry=-11.0, rb=-0.4, lean=-0.14, yaw=0.4)


def _shaku(g, b, e):
    s = _s(b)
    _hips(g, s, 3.0, e)
    _dip(g, 2.8 * e * abs(math.cos(PI * b)))
    g.update(lx=8.5 + 2.4 * s, ly=6.5 - 2.6 * abs(s), lb=-0.9, rx=-8.5 + 2.4 * s, ry=9.0 - 2.6 * abs(s), rb=0.9, head=-0.13 * s)


def _shoki(g, b, e):
    q, d = (b % 2) / 2, 1 if int(b / 2) % 2 else -1        # down in one beat, and the hand comes up with him in the next
    low = math.sin(PI * q)
    _dip(g, 7.0 * low * e)
    up = 0.5 - 0.5 * math.cos(PI * min(1, q * 1.6))
    s, o = ("r", "l") if d > 0 else ("l", "r")
    g.update({s + "x": (6 + 5 * up) * d, s + "y": 15 - 28 * up * min(1.1, e), s + "b": -0.7 * d, o + "x": -7.0 * d, o + "y": 8.5, o + "b": 0.9 * d, "lean": 0.10 * d * low, "yaw": 0.35 * d})


def _azonto(g, b, e):
    s, d = _s(b), 1 if int(b / 4) % 2 else -1
    _hips(g, s, 2.6, e)
    _dip(g, 1.8 * e * _hit(b))
    k, o = ("r", "l") if d > 0 else ("l", "r")
    a = b * 2 * PI
    g.update({k + "x": 7.5 * d + 3.0 * math.cos(a), k + "y": -4 + 3.5 * math.sin(a), k + "b": -0.7 * d, o + "x": -6.0 * d, o + "y": 10 + 1.5 * s, o + "b": 0.95 * d, "yaw": 0.3 * d})


# ── amapiano ──
def _low(g, b, e):
    s = math.sin(PI * b / 2)                               # slow and deep, two beats to a side
    _dip(g, 5.0 + 1.8 * e * _hit(b))
    g.update(x=3.4 * s * e, lean=0.15 * s, head=-0.16 * s, lx=-7 + 4 * s, ly=11 - 3 * _hit(b), lb=-0.8, rx=7 + 4 * s, ry=11 - 3 * _hit(b + 0.5), rb=0.8, nod=0.3, lift=0.7 * _hit(b))


def _dust(g, b, e):
    d = 1 if int(b / 2) % 2 else -1                        # the dust is brushed off one shoulder, then the other
    flick = _hit(b * 2, 3)
    s, o = ("r", "l") if d < 0 else ("l", "r")
    _dip(g, 3.0 + 1.5 * _hit(b) * e)
    k = 1 if s == "l" else -1
    g.update({s + "x": k * (13.0 + 3.0 * flick), s + "y": 0.5 - 2.5 * flick, s + "b": -0.9 * k, o + "x": k * 5.0, o + "y": 12.0, o + "b": 0.8 * k, "head": 0.14 * k, "yaw": 0.35 * k, "x": 2.0 * _s(b / 2) * e})


def _turn(g, b, e):
    a = b * PI / 2
    _dip(g, 2.0 * e * _hit(b))
    g.update(yaw=math.cos(a) if b % 8 < 4 else g["yaw"], lx=-11.5 + 2 * _s(b), ly=2 + 4 * _s(b), lb=0.5, rx=11.5 + 2 * _s(b), ry=2 - 4 * _s(b), rb=-0.5, x=2.4 * _s(b) * e)


# ── hip hop, trap, drill, phonk ──
def _bounce(g, b, e):
    h = _hit(b, 3.5)
    _dip(g, 3.2 * h * e)
    g.update(nod=1.0 * h, x=2.0 * _s(b / 2), lean=0.06 * _s(b / 2), rx=11.0, ry=-3.0 + 6.5 * h, rb=-0.6, lx=-5.0, ly=11.5 - 2 * h, lb=-0.9, yaw=0.25 * _s(b / 4))


def _stance(g, b, e):                                      # arms folded, only the head knows the beat
    _dip(g, 1.5 * _hit(b))
    g.update(lx=9.5, ly=8.4, lb=-0.9, rx=-9.5, ry=7.2, rb=0.9, nod=1.1 * _hit(b, 3) * e, lean=-0.07 + 0.03 * _s(b), yaw=0.4 * (1 if int(b / 4) % 2 else -1), brow=-0.5, smile=0.3)


def _armwave(g, b, e):                                     # a wave from one hand through him to the other
    w = [math.sin(PI * b / 2 - k) for k in (0.0, 0.9, 1.8)]
    g.update(lx=-16.0, ly=-1.0 + 6.0 * w[0] * e, lb=0.5 * w[1], x=1.5 * w[1], lean=0.06 * w[1], rx=16.0, ry=-1.0 + 6.0 * w[2] * e, rb=-0.5 * w[1], head=0.10 * w[1])
    _dip(g, 1.5 + 1.5 * w[1])


def _handsup(g, b, e):
    h = _hit(b, 3)
    _dip(g, 3.5 * h * e)
    g.update(lx=-7.0 - 2 * h, ly=-13.5 + 6 * h, lb=0.4, rx=7.0 + 2 * h, ry=-13.5 + 6 * h, rb=-0.4, nod=0.6 * h, lean=0.07 * _s(b / 2), x=2.0 * _s(b / 2))


def _triplet(g, b, e):                                     # drill: three against the beat, low and sharp
    c = b * 1.5
    h, d = _hit(c, 5), 1 if int(c) % 2 else -1
    s, o = ("r", "l") if d > 0 else ("l", "r")
    _dip(g, 2.0 + 2.2 * _hit(b) * e)
    g.update({s + "x": 5 * d + 6.5 * d * h * e, s + "y": 6.0 - 6.0 * h, s + "b": -0.8 * d, o + "x": -4.5 * d, o + "y": 9.0, o + "b": 0.9 * d, "lift": 1.1 * h, "lean": 0.11 * d * h, "yaw": 0.35 * d, "brow": -0.6, "smile": 0.15})


def _shoulders(g, b, e):
    a, c = _hit(b, 4), _hit(b + 0.5, 4)
    _dip(g, 2.5 * a * e)
    g.update(lift=1.6 * a + 0.8 * c, lx=-9.0 + 4 * a, ly=9.0 - 3 * a, lb=-0.8, rx=9.0 - 4 * c, ry=9.0 - 3 * c, rb=0.8, head=0.12 * _s(b), nod=0.5 * a, x=1.6 * _s(b), brow=-0.4)


def _glitch(g, b, e):                                      # phonk: he moves in hard steps, like a film with pictures missing
    q = math.floor(b * 2) / 2
    s = _s(q + 0.25)
    d = 1 if int(q) % 2 else -1
    _dip(g, 3.0 * (q % 1 < 0.4) * e)
    g.update(nod=1.3 * (q % 1 < 0.4), x=3.0 * d, lean=-0.13 * d, head=0.12 * d, lx=-12 if d > 0 else 6, ly=-9 if d > 0 else 6, lb=0.7, rx=-6 if d > 0 else 12, ry=6 if d > 0 else -9, rb=-0.7, yaw=0.5 * s, brow=-0.8, smile=0.1)


def _bang(g, b, e):
    h = _hit(b, 3)
    _dip(g, 4.0 * h * e)
    g.update(nod=1.7 * h - 0.4, lx=-5 - 2 * h, ly=-6 + 9 * h, lb=0.95, rx=5 + 2 * h, ry=-6 + 9 * _hit(b + 0.5, 3), rb=-0.95, brow=-0.7, x=1.5 * _s(b))


# ── gospel, highlife, reggae ──
def _praise(g, b, e):                                      # both hands up to heaven, swaying
    s = math.sin(PI * b / 2)
    g.update(x=2.8 * s, lean=0.10 * s, head=-0.08 * s, nod=-0.7, lx=-6.0 + 4.0 * s, ly=-14.5 - 1.5 * e, lb=0.35, rx=6.0 + 4.0 * s, ry=-14.5 - 1.5 * e, rb=-0.35, lid=0.8 if b % 8 > 4 else 0.0, smile=0.9, brow=0.6)
    _dip(g, 1.4 * _hit(b))


def _clapping(g, b, e):                                    # on two and four
    c = _hit((b + 1) / 2, 7) if (b + 1) % 2 < 1 else 0.0
    k = 1 - min(1.0, c * 1.4)
    g.update(lx=6.6 - 7.5 * k, ly=2.0 + 2 * k, lb=-1.0, rx=-6.6 + 7.5 * k, ry=2.0 + 2 * k, rb=1.0, x=2.6 * _s(b / 2) * e, lean=0.08 * _s(b / 2), smile=1.0, brow=0.5, nod=0.4 * c)
    _dip(g, 2.0 * _hit(b) * e)


def _joy(g, b, e):                                         # jumping and turning for joy
    j = abs(_s(b))
    g.update(air=6.0 * j * e, lx=-10.0 - 2 * j, ly=-9.0 - 5 * j, lb=0.5, rx=10.0 + 2 * j, ry=-9.0 - 5 * _s(b + 0.5) ** 2, rb=-0.5, smile=1.0, brow=0.9, yaw=math.cos(b * PI) if b % 8 > 6 else 0.0)
    _dip(g, 2.5 * (j < 0.2))


def _handkerchief(g, b, e):                                # highlife: a white cloth circles over his head
    a, s = b * PI, _s(b / 2)
    g.update(rx=5.0 + 5.0 * math.cos(a), ry=-13.0 + 2.6 * math.sin(a), rb=-0.4, lx=-6.5, ly=10.0, lb=-0.95, smile=0.9, yaw=0.45 * s)
    _hips(g, _s(b), 2.4, e)
    _dip(g, 1.6 * _hit(b))


def _slide(g, b, e):
    s = _s(b / 2)
    g.update(x=4.0 * s * e, lean=-0.10 * s, head=0.10 * s, lx=-8 + 3 * s, ly=6 - 3 * s, lb=-0.8, rx=8 + 3 * s, ry=6 + 3 * s, rb=0.8, smile=0.8)
    _dip(g, 2.2 * abs(math.cos(PI * b)))


def _skank(g, b, e):                                       # reggae lives between the beats
    h, d = _hit(b + 0.5, 3), 1 if int(b + 0.5) % 2 else -1
    s, o = ("r", "l") if d > 0 else ("l", "r")
    _dip(g, 3.0 * h * e)
    g.update({s + "x": 4.0 * d, s + "y": 2.0 + 6 * (1 - h), s + "b": -1.0 * d, o + "x": -7.0 * d, o + "y": 10.0, o + "b": 0.9 * d, "lean": -0.10, "nod": -0.5 + 0.9 * h, "x": 1.8 * d * h, "lid": 0.4, "smile": 0.7})


def _easy(g, b, e):
    s = _s(b / 2)
    g.update(x=2.6 * s, lean=0.10 * s, head=0.14 * s, nod=-0.3, lx=-10.5, ly=4 + 3 * s, lb=0.6, rx=10.5, ry=4 - 3 * s, rb=-0.6, lid=0.45, smile=0.8)
    _dip(g, 2.4 * _hit(b + 0.5, 3))


# ── slow songs ──
def _heart(g, b, e):                                       # a hand on the heart, the other reaches out
    k, s = 0.5 - 0.5 * math.cos(PI * b / 4), math.sin(PI * b / 4)
    g.update(lx=6.0, ly=5.0, lb=-1.0, rx=4.0 + 10.0 * k, ry=7.0 - 9.0 * k * e, rb=-0.7 + 0.5 * k, lean=0.07 * s, x=1.6 * s, head=0.10 * s, nod=-0.3 * k, lid=0.75 if k < 0.45 else 0.1, brow=0.7, smile=0.4, yaw=0.35 * k)


def _reach(g, b, e):
    k, s = 0.5 - 0.5 * math.cos(PI * b / 4), math.sin(PI * b / 4)
    g.update(lx=-5.0 - 7.0 * k, ly=10.0 - 21.0 * k, lb=0.4, rx=5.0 + 7.0 * k, ry=10.0 - 21.0 * k, rb=-0.4, nod=-0.8 * k, lid=0.8 * (k > 0.6), brow=0.9, x=1.8 * s, lean=0.06 * s, smile=0.5)


def _bodywave(g, b, e):
    w = math.sin(PI * b / 2)
    g.update(x=2.6 * w * e, lean=-0.13 * w, head=0.15 * math.sin(PI * b / 2 - 1), lx=-6 + 5 * w, ly=9 - 5 * abs(w), lb=-0.7, rx=6 + 5 * w, ry=9 - 5 * abs(w), rb=0.7, lid=0.4, smile=0.6)
    _dip(g, 2.0 + 1.6 * math.cos(PI * b / 2))


def _rock(g, b, e):                                        # lullaby: he rocks something small in his arms
    s = math.sin(PI * b / 2)
    g.update(lx=8.0 + 2 * s, ly=9.5 + 1.2 * s, lb=-0.9, rx=-6.0 + 2 * s, ry=11.0 - 1.2 * s, rb=0.9, x=1.8 * s, lean=0.06 * s, head=0.16, nod=0.8, ey=0.8, lid=0.35, smile=0.7)


# ── pop, beatbox, and the singer himself ──
def _point(g, b, e):
    d = 1 if int(b) % 2 else -1
    h = _hit(b, 2.5)
    s, o = ("r", "l") if d > 0 else ("l", "r")
    g.update({s + "x": 11.0 * d, s + "y": -13.0 * min(1.0, 0.6 + h), s + "b": -0.2 * d, o + "x": -6.5 * d, o + "y": 10.0, o + "b": 0.95 * d, "x": -2.2 * d * e, "lean": 0.10 * d, "yaw": 0.4 * d, "smile": 0.9})
    _dip(g, 2.4 * h)


def _mic(g, b, e):                                         # one hand holds the microphone, the other tells the story
    s, k = _s(b / 2), 0.5 - 0.5 * math.cos(PI * b / 2)
    g.update(rx=-4.6, ry=-2.6, rb=1.0, mic=1.0, lx=-8.0 - 5.0 * k, ly=6.0 - 8.0 * k * e, lb=0.8 - 0.5 * k, x=2.0 * s, lean=0.07 * s, head=0.07 * s, nod=0.3 * _hit(b), brow=0.4, yaw=-0.25 * k)
    _dip(g, 1.8 * _hit(b) * e)


def _boxing(g, b, e):                                      # beatbox: hands cupped round the microphone, the chest does the drums
    h = _hit(b, 5)
    g.update(rx=-4.8, ry=-3.0, rb=1.0, lx=4.2, ly=-2.6, lb=-1.0, mic=1.0, nod=0.5 + 0.7 * h, lift=0.9 * _hit(b + 0.5, 5), lean=0.05 * _s(b), brow=-0.3, x=1.2 * _s(b))
    _dip(g, 2.6 * h * e)


MOVES = {
    "afrobeats": (_legwork, _mic, _shaku, _azonto, _shoki, _handsup), "amapiano": (_low, _mic, _dust, _shaku, _turn), "hiphop": (_bounce, _mic, _armwave, _stance, _handsup),
    "trap": (_handsup, _mic, _shoulders, _bounce), "drill": (_triplet, _mic, _shoulders, _stance), "phonk": (_glitch, _bang, _shoulders, _bang), "gospel": (_praise, _clapping, _mic, _joy),
    "highlife": (_handkerchief, _slide, _mic, _azonto), "reggae": (_skank, _mic, _easy), "rnb": (_bodywave, _mic, _heart), "ballad": (_heart, _mic, _reach), "lullaby": (_rock,),
    "pop": (_point, _mic, _clapping, _armwave, _turn), "beatbox": (_boxing, _bang, _boxing, _glitch),
}
MOVES["afro-amapiano"] = (_low, _legwork, _mic, _dust, _shaku)
TINTS = {"afrobeats": (255, 172, 64), "amapiano": (255, 128, 92), "afro-amapiano": (255, 146, 72), "hiphop": (255, 206, 84), "trap": (176, 104, 255), "drill": (96, 140, 255), "phonk": (255, 64, 150),
         "gospel": (255, 226, 140), "highlife": (130, 232, 120), "reggae": (96, 222, 116), "rnb": (206, 112, 236), "ballad": (140, 176, 255), "lullaby": (160, 164, 244), "pop": (255, 120, 200), "beatbox": (70, 224, 220)}


def family(style: str) -> str:
    s = (style or "").split("+")[0].lower().strip()
    return s if s in MOVES else {"hip hop": "hiphop", "hip-hop": "hiphop", "rap": "hiphop", "afrobeat": "afrobeats", "afro": "afrobeats", "uk drill": "drill", "r&b": "rnb"}.get(s, "pop")


def bpm(style: str) -> float:
    return float(BPM[family(style)])


def pose(g: dict, style: str, beat: float, loud: float, seated: bool = False):
    """Dance: change the pose `g` to what he does at this beat. `loud`: 0 to 1, how loud the music is now."""
    moves = MOVES[family(style)]
    if "+" in style:                                       # two kinds of music mixed: a move of the one, a move of the other
        moves = [m for pair in zip(moves, MOVES[family(style.split("+")[1])], strict=False) for m in pair]
    still = {k: g[k] for k in ("x", "hip", "air", "lean")}
    g["smile"] = max(0.6, g["smile"])
    moves[int(beat // 8) % len(moves)](g, beat, 0.65 + 0.6 * min(1.0, loud))
    if seated:                                             # told to stay on the floor: he dances with the rest of him
        g.update(still)
