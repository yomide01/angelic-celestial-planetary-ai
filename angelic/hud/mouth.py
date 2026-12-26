"""Beatboxing: a beat made by one mouth, not by a drum machine.

Every sound is air let go somewhere in the mouth (lips, tongue tip, back of the tongue) and coloured by the space in front of it,
made afresh for each hit, so no two are the same. One mouth makes one sound at a time: the next one cuts the last one off, and now
and then it has to breathe. Under the hook Angelic hums the bass with its own voice, broken off by the drums as a real one is.
"""
from __future__ import annotations

import numpy as np
from scipy.signal import fftconvolve, lfilter

from . import vocal
from .vocal import SR, band

# B = lips ("b"), K = back of the tongue ("k"), P = "pf", t = tongue tip, s = open "ts", r = quick roll of t's, c = click, h = breath in
BEATS = {
    "hiphop": dict(verse=["B.t.K.t.BBt.K.t.", "B.tBK.t.tBt.K.ts"], hook=["BttcK.tBtBt.K.ts", "B.tBKtt.BBt.P.s."], fill="B.tBK.K.BtKtPcKc"),
    "trap": dict(verse=["B.tttttBP.ttB.ts", "B.ttr.t.P.tBt.r."], hook=["B.trttBtP.rtBtBs", "BBttrtt.P.tBrtsc"], fill="B.r.B.r.P.BBrBPc"),
    "afro": dict(verse=["B.tct.c.B.t.K.tc", "B.tct.cBB.tcK.t."], hook=["B.tcttcBB.tcKtct", "BttctBc.B.tcKtcs"], fill="B.tct.c.BtBcKcKc"),
    "house": dict(verse=["B.s.K.s.B.s.K.s.", "B.s.K.sBB.s.K.st"], hook=["B.stK.sBB.stK.sc", "B.sBK.s.BtsBKtst"], fill="B.s.K.s.BBKtKtPc"),
}
KIND = {"trap": "trap", "drill": "trap", "afrobeats": "afro", "afro-amapiano": "afro", "highlife": "afro", "reggae": "afro", "amapiano": "house", "pop": "house"}


def _ring(x, *peaks):
    """The mouth as a few resonances: (Hz, width in Hz, how strong)."""
    out = np.zeros_like(x)
    for f, w, g in peaks:
        r = np.exp(-np.pi * w / SR)
        a = [1, -2 * r * np.cos(2 * np.pi * f / SR), r * r]
        y = lfilter([1 - r], a, x)
        out += g * y / max(1e-9, float(np.sqrt(np.mean(y ** 2)))) * float(np.sqrt(np.mean(x ** 2)) + 1e-9)
    return out


def _env(n, up, fall):
    t = np.arange(n) / SR
    return np.minimum(1, t / up) * np.exp(-np.maximum(0, t - up) / fall)


def _norm(x):
    return x / max(1e-9, float(np.abs(x).max()))


def lips(rng, hard=1.0):
    """'B': pressed lips burst open and flap a few times, slower and slower, in front of a round, closed mouth."""
    n = int(rng.uniform(.13, .17) * SR)
    t = np.arange(n) / SR
    f = rng.uniform(50, 58) + rng.uniform(95, 140) * np.exp(-t / rng.uniform(.016, .024))
    f *= 1 + .05 * vocal._slow_noise(n, 30, rng, SR)
    ph = np.cumsum(f) / SR
    flap = np.maximum(0, np.sin(2 * np.pi * ph)) ** 1.6 - .32                    # lips clap shut: lopsided, not a pure tone
    flap *= 1 + .18 * vocal._slow_noise(n, 60, rng, SR)
    body = _ring(flap, (rng.uniform(82, 100), 70, 1.0), (rng.uniform(230, 290), 120, .42), (rng.uniform(620, 760), 200, .13)) * _env(n, .002, rng.uniform(.042, .058))
    puff = _ring(rng.standard_normal(n), (rng.uniform(420, 560), 300, .8), (rng.uniform(1000, 1300), 500, .7), (rng.uniform(2200, 2900), 900, .4)) * _env(n, .001, .011)
    tail = band(rng.standard_normal(n), 250, 1400) * _env(n, .02, .04) * .05
    return _norm(_norm(body) + .6 * hard * _norm(puff) + tail) * _fade(n)


def back(rng, hard=1.0):
    """'K': the back of the tongue lets go: a tight knock near 1.8 kHz, then breath through an open mouth."""
    n = int(rng.uniform(.12, .17) * SR)
    x = rng.standard_normal(n)
    f2 = rng.uniform(1550, 2000)
    knock = _ring(x, (f2, 260, 1.0), (rng.uniform(3300, 4000), 600, .45), (rng.uniform(900, 1100), 300, .35)) * _env(n, .0008, .007)
    air = _ring(x, (rng.uniform(700, 850), 220, .7), (f2 * .95, 260, .8), (rng.uniform(2600, 2900), 420, .6), (rng.uniform(4300, 5200), 1300, .7)) \
        * _env(n, .006, rng.uniform(.03, .042))
    chest = np.sin(2 * np.pi * np.cumsum(170 + 90 * np.exp(-np.arange(n) / SR / .012)) / SR) * _env(n, .002, .022)
    return _norm(_norm(knock) + .62 * hard * _norm(air) + .22 * chest) * _fade(n)


def pf(rng, hard=1.0):
    """'Pf': a small lip pop that turns straight into air between teeth and lip."""
    n = int(rng.uniform(.17, .22) * SR)
    pop = lips(rng, .6)[:n]
    air = band(rng.standard_normal(n), 900, 9500) + .8 * _ring(rng.standard_normal(n), (rng.uniform(1900, 2500), 900, 1.0))
    out = _norm(air) * _env(n, .009, rng.uniform(.045, .06)) * .9
    out[:len(pop)] += .55 * pop
    return _norm(out) * _fade(n)


def tip(rng, hard=1.0, long=0.0):
    """'t' / 'ts': the tongue tip lets go behind the teeth; `long` seconds of hiss after it."""
    n = int((rng.uniform(.045, .06) + long) * SR)
    x = rng.standard_normal(n)
    f = rng.uniform(4600, 5600)
    y = _ring(x, (f, 1300, 1.0), (rng.uniform(7600, 8600), 1900, .8), (rng.uniform(2800, 3300), 700, .16))
    env = _env(n, .0008, rng.uniform(.010, .015)) if not long else np.maximum(_env(n, .001, .012), .55 * _env(n, .012, long * .45))
    return _norm(y * env) * _fade(n)


def click(rng, hard=1.0):
    """'c': the tongue snaps off the roof of the mouth: a hollow knock."""
    n = int(.06 * SR)
    x = np.zeros(n)
    x[:12] = rng.standard_normal(12)
    f = rng.uniform(1050, 1450)
    return _norm(_ring(x, (f, 90, 1.0), (f * 2.3, 240, .45), (f * .55, 120, .3)) + .05 * rng.standard_normal(n) * _env(n, .001, .006)) * _fade(n)


def _fade(n):
    out = np.ones(n)
    out[-240:] = np.linspace(1, 0, 240)
    return out


LOUD = {"B": 1.0, "K": .72, "P": .7, "t": .24, "s": .3, "c": .34, "r": .2}


def beat(style: str, sections: list[str], key: int, s: dict, rng, hum: vocal.Take | None = None) -> np.ndarray:
    """The whole beat, stereo: one mouth close to a microphone in a small room."""
    book = BEATS[KIND.get(style, "hiphop")]
    step, bars = 60 / s["bpm"] / 4, len(sections)
    size = int((bars * 16 * step + 1.2) * SR)
    out, low = np.zeros(size), np.zeros(size)
    swing = max(s.get("swing", 0), .08 if book is BEATS["hiphop"] else .03) * step
    hits = []
    for b, part in enumerate(sections):
        nxt = sections[b + 1] if b + 1 < bars else "outro"
        if part == "outro":
            row = "B..............."
        elif part == "intro":
            row = book["verse"][0]
        elif nxt != part and nxt != "outro" or b % 8 == 7:
            row = book["fill"]
        else:
            row = book["hook" if part == "hook" else "verse"][b % 2]
        row = list(row)
        if b % 2 and part != "outro" and row[-1] in ".st" and b % 4 == 3 - (part == "intro"):
            row[-2:] = ["h", "."]                                               # out of air: breathe in on the last beat
        if b % 4 == 1 and part == "verse" and rng.random() < .6:                  # never quite the same bar twice
            free = [k for k in range(16) if row[k] == "."]
            row[int(rng.choice(free))] = "t"
        for k, c in enumerate(row):
            if c != ".":
                hits.append((b * 16 + k, c, part))
    rush = 0.0
    when = []
    for k, c, part in hits:
        rush = .8 * rush + float(rng.normal(0, .003))                             # people drift a little, and pull themselves back
        when.append(max(0, k * step + (swing if k % 2 else 0) + rush + float(rng.normal(0, .003)) + (.006 if c in "KP" else 0)))
    for i, (k, c, part) in enumerate(hits):
        at = int(when[i] * SR)
        accent = (1.0 if k % 4 == 0 else .82 if k % 2 == 0 else .68) if c in "tsc" else 1.0
        v = LOUD.get(c, 1) * accent * float(rng.uniform(.86, 1.1)) * (1 if part != "intro" else .85)
        if c == "h":
            y = vocal.breath(1.7 * step, rng) * .30
        elif c == "r":
            y = np.zeros(int(step * 1.05 * SR))
            for q in range(3):
                z = tip(rng) * (.75 + .15 * q)
                a = int(q * step / 3 * SR)
                y[a:a + len(z)] += z[:len(y) - a]
        else:
            y = {"B": lips, "K": back, "P": pf, "t": tip, "c": click}.get(c, tip)(rng) if c != "s" else tip(rng, long=min(.2, 1.4 * step))
        y = y * v
        if i + 1 < len(hits):                                                    # the next sound needs the mouth
            room = int((when[i + 1] - when[i]) * SR)
            if len(y) > room > 60:
                y = y[:room].copy()
                m = min(200, room // 2)
                y[-m:] *= np.linspace(1, 0, m)
        y = y[:max(0, size - at)]
        out[at:at + len(y)] += y
    if hum is not None and hum.syls:
        for b, part in enumerate(sections):
            if part not in ("hook", "verse") or (part == "verse" and b % 4 < 2):
                continue
            name = s["chords"][(b - 2) % len(s["chords"])]
            root = key + int(name.rstrip("m"))
            root -= 12 if root > 50 else 0
            root += 12 if root < 41 else 0
            third = 3 if name.endswith("m") else 4
            plan = [(0, 5, 0), (6, 3, 0), (10, 2, third), (12, 3, 0)] if b % 2 == 0 else [(0, 5, 0), (6, 3, 7), (10, 4, 0)]
            notes = [vocal.Note(k * step, n * step, root + up, .5, True) for k, n, up in plan][:len(hum.syls)]
            t0, y = vocal.sing(hum, notes, rng, dict(vib=0.0, scoop=.8, fall=2.0))
            i = max(0, int((b * 16 * step + t0) * SR))
            y = y[:max(0, size - i)]
            low[i:i + len(y)] += y
        low = band(low, 70, 950)
        low = low / max(1e-6, float(np.percentile(np.abs(low), 99.5))) * .24
        busy = np.sqrt(np.maximum(band(out ** 2, None, 14, 1), 0))
        low *= 1 - .85 * np.clip(busy / .16, 0, 1)                                # a drum in the mouth stops the hum
    x = out + low
    x = x + .25 * band(x, 90, 220) - .25 * band(x, 3200, 5200)                    # close to the microphone: warm, not sharp
    ear = np.random.default_rng(3)
    n = int(.35 * SR)
    room = np.stack([band(ear.standard_normal(n), 250, 5000) * np.exp(-np.arange(n) / SR * 17) for _ in (0, 1)], 1)
    room /= np.sqrt((room ** 2).sum(0))
    wet = np.stack([fftconvolve(x, room[:, c])[:size] for c in (0, 1)], 1)
    return np.tanh(x[:, None] * .9 + .10 * wet)
