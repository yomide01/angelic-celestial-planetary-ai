"""Angelic's songs: words set to a tune and a rhythm, sung in its own voice over a beat in the style asked for. Also rap and beatboxing.

First choice for a whole song: `studio`, an open music model (ACE-Step, free within a small daily allowance). When that isn't
available Angelic performs by itself. The song is planned from the words alone (which syllable falls on which beat, on which
note), so the voice can be asked to say each line about as slowly and as high as it will be sung; `vocal` then moves that
recording onto the notes without rebuilding it. Lines are finished one after another, so the song starts while later ones are
still being made. Music is arranged here with numpy, differently for every song; the beatbox is in `mouth`.
"""
from __future__ import annotations

import logging
import re
import zlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy.ndimage import maximum_filter1d, uniform_filter1d
from scipy.signal import butter, fftconvolve, lfilter

from . import vocal

log = logging.getLogger("angelic.singer")
SR = 24000
MAJOR, MINOR = [0, 2, 4, 7, 9], [0, 3, 5, 7, 10]       # pentatonic: every note fits the chords
INTRO = 2

# Music: bpm; scale; chords (semitones from the key, one per bar); drums on 16 steps (x = hit, o = soft); bass and keys; swing.
# Words: `on` = how strongly each 16th calls for a stressed syllable (0-9); `gaps` = how unusual each distance between two syllables
# is here, in 16ths (0 = the style's own rhythm); `voice` = how it's sung (see vocal.STYLE); `runs` = chance of gliding through
# several notes at a line's end; `late` = seconds behind the beat; `choir` = voices behind the hook.
STYLES: dict[str, dict] = {
    "pop": dict(bpm=104, scale=MAJOR, chords=["0", "7", "9m", "5"], kick="x.......x.x.....", snare="....x.......x...", hat="x.x.x.x.x.x.x.x.",
                bass="root8", keys="pulse", on="9.4.7.4.8.4.7.5.", gaps={2: 0, 3: .3, 4: .25, 1: .9, 6: .6}, choir="double",
                voice=dict(vib=.32, scoop=.3, settle=.031)),
    "hiphop": dict(bpm=88, scale=MINOR, chords=["0m", "0m", "8", "7m"], kick="x..x......xx....", snare="....x.......x..o", hat="x.x.x.xox.x.x.xo",
                   bass="kick", keys="stab", swing=0.16, rap=True, on="8364936583649365", gaps={1: 0, 2: .05, 3: .35}, late=.012, choir="double"),
    "trap": dict(bpm=70, scale=MINOR, chords=["0m", "0m", "8", "7m"], kick="x.....x...x.....", snare="........x.......", hat="xoxoxoxoxoxoxoxo", roll=True,
                 bass="808", keys="pad", rap=True, on="8465746594657465", gaps={1: 0, 2: .1, 3: .3}, choir="double"),
    "drill": dict(bpm=71, scale=MINOR, chords=["0m", "8", "0m", "7m"], kick="x..x....x.....x.", snare="......x.......x.", hat="x..x..x.x..x..x.", roll=True,
                  bass="slide", keys="pad", rap=True, on="9338339349338393", gaps={1: .05, 2: 0, 3: .02}, choir="double"),
    "afrobeats": dict(bpm=104, scale=MAJOR, chords=["0", "9m", "5", "7"], kick="x..o....x..o....", snare="...x..x.....x...", hat="..x...x...x...x.",
                      shaker=True, conga=".x..x..x.x..x.xx", bass="bounce", keys="offbeat", on="8.39.38.7.39.38.", gaps={3: 0, 2: .05, 1: .75, 4: .5, 5: .8},
                      late=.012, runs=.3, choir="third", voice=dict(vib=.26, scoop=.45, fall=1.8, settle=.029)),
    "highlife": dict(bpm=116, scale=MAJOR, chords=["0", "5", "7", "0"], kick="x...x...x...x...", snare="....x..x....x..x", hat="x.xxx.xxx.xxx.xx",
                     conga="x..x..x...x.x...", shaker=True, bass="walk", keys="guitar", on="7.48.49.5.48.49.", gaps={2: 0, 4: .1, 3: .15, 1: .9, 6: .4},
                     choir="third", voice=dict(vib=.3, scoop=.25, fall=.8, settle=.031)),
    "amapiano": dict(bpm=112, scale=MINOR, chords=["0m", "0m", "5m", "8"], kick="x...x...x...x...", snare="....o.......o..o", hat="..x...x...x...x.",
                     shaker=True, conga="..x..x....x..x..", bass="logdrum", keys="stab", on="5.38.39.4.38.39.", gaps={3: 0, 2: .15, 4: .2, 1: .9, 6: .4},
                     late=.01, choir="third", voice=dict(vib=.26, scoop=.35, fall=1.6)),
    "afro-amapiano": dict(bpm=110, scale=MINOR, chords=["0m", "8", "3", "10"], kick="x...x...x...x...", snare="...x..x....x..x.", hat="..x...x...x...x.",
                          shaker=True, conga="x..x..x...x.x...", bass="logdrum", keys="offbeat", on="8.39.38.6.39.38.", gaps={3: 0, 2: .05, 1: .8, 4: .4},
                          late=.012, runs=.25, choir="third", voice=dict(vib=.26, scoop=.45, fall=1.6)),
    "rnb": dict(bpm=74, scale=MINOR, chords=["8", "10", "0m", "3"], kick="x.....x..x......", snare="....x.......x...", hat="x.xox.x.x.xox.xo",
                bass="808", keys="pad", swing=0.1, on="8.46536.7.465366", gaps={1: .2, 2: 0, 3: .05, 4: .35}, late=.028, runs=.75, choir="third",
                voice=dict(vib=.42, scoop=.7, fall=1.5, settle=.026, damp=.7)),
    "gospel": dict(bpm=78, scale=MAJOR, chords=["0", "5", "9m", "7"], kick="x.......x.......", snare="....x.......x...", hat="x.x.x.x.x.x.x.x.",
                   bass="root8", keys="organ", swing=0.3, on="9.3.7.3.9.3.7.5.", gaps={2: .1, 4: 0, 6: .25, 3: .6, 1: 1.2}, runs=.6, choir="choir",
                   voice=dict(vib=.55, scoop=.6, fall=.7, rate=5.3, settle=.027)),
    "reggae": dict(bpm=76, scale=MAJOR, chords=["0", "5", "0", "7"], kick="........x.......", snare="........x.......", hat="x.x.x.x.x.x.x.x.",
                   bass="bounce", keys="skank", on="5.4.9.4.7.4.9.4.", gaps={2: 0, 3: .15, 4: .2, 1: .5}, late=.018, choir="third",
                   voice=dict(vib=.2, scoop=.4, fall=1.6)),
    "ballad": dict(bpm=70, scale=MAJOR, chords=["0", "7", "9m", "5"], kick="x.......x.......", snare="............o...", hat="....o.......o...",
                   bass="long", keys="arp", on="9.3.7.3.8.3.7.4.", gaps={2: 0, 4: .1, 3: .35, 6: .3, 1: 1.2}, late=.01, runs=.25, choir="double",
                   voice=dict(vib=.5, scoop=.5, fall=.6, rate=5.2, settle=.024, damp=.7)),
    "lullaby": dict(bpm=66, scale=MAJOR, chords=["0", "5", "0", "7"], kick="................", snare="................", hat="................",
                    bass="long", keys="arp", on="9...6...8...6...", gaps={4: 0, 2: .15, 6: .2, 1: 2}, choir="",
                    voice=dict(vib=.34, scoop=.25, fall=.4, rate=5.0, settle=.022, damp=.75)),
}
ALIASES = {"happy": "pop", "sad": "ballad", "slow": "ballad", "calm": "lullaby", "soft": "lullaby", "love": "rnb", "rap": "hiphop",
           "hip-hop": "hiphop", "hip hop": "hiphop", "boom bap": "hiphop", "afro": "afrobeats", "afrobeat": "afrobeats",
           "afropop": "afrobeats", "afro amapiano": "afro-amapiano", "afropiano": "afro-amapiano", "piano": "amapiano", "r&b": "rnb",
           "phonk": "trap", "uk drill": "drill", "worship": "gospel", "praise": "gospel", "juju": "highlife", "dancehall": "reggae", "birthday": "pop"}


def style_name(s: str) -> str:
    s = re.sub(r"\s+", " ", (s or "pop").strip().lower())
    return s if s in STYLES else ALIASES.get(s, "pop")


# ── small sound tools ──
def _hz(midi):
    return 440.0 * 2 ** ((np.asarray(midi, float) - 69) / 12)


def _band(x, lo=None, hi=None, order=2):
    ny = SR / 2
    if lo and hi:
        b, a = butter(order, [lo / ny, min(hi, ny * .98) / ny], "band")
    elif lo:
        b, a = butter(order, lo / ny, "high")
    else:
        b, a = butter(order, hi / ny, "low")
    return lfilter(b, a, x)


def _t(sec):
    return np.arange(int(sec * SR)) / SR


def _limit(x, top=0.9):
    """Turn loud moments down smoothly (no clipping, so nothing sounds distorted). Mono or stereo."""
    n = int(0.012 * SR)
    peak = np.abs(x) if x.ndim == 1 else np.abs(x).max(1)
    gain = uniform_filter1d(np.minimum(1.0, top / np.maximum(maximum_filter1d(peak, 2 * n + 1), 1e-9)), n)
    return x * (gain if x.ndim == 1 else gain[:, None])


def _norm(x, peak=1.0):
    return x * (peak / max(1e-9, float(np.abs(x).max())))


def _add(track, at: float, sound, gain=1.0):
    i = int(at * SR)
    if i < 0:
        sound, i = sound[-i:], 0
    if i < len(track) and len(sound):
        n = min(len(sound), len(track) - i)
        track[i:i + n] += sound[:n] * gain


class Kit:
    """The drum sounds, made once."""

    def __init__(self, rng):
        n = rng.standard_normal
        t = _t(0.32)
        self.kick = _norm(np.sin(2 * np.pi * np.cumsum(46 + 120 * np.exp(-t * 32)) / SR) * np.exp(-t * 11)
                          + 0.12 * _band(n(len(t)), 2000) * np.exp(-t * 200))
        t = _t(0.22)
        self.snare = _norm(_band(n(len(t)), 1300, 8000) * np.exp(-t * 22) + 0.6 * np.sin(2 * np.pi * 190 * t) * np.exp(-t * 28))
        t = _t(0.06)
        self.hat = _norm(_band(n(len(t)), 7000) * np.exp(-t * 85))
        t = _t(0.07)
        self.shaker = _norm(_band(n(len(t)), 4500, 9500) * np.sin(np.pi * np.minimum(1, t / 0.07)) ** 2)
        t = _t(0.05)
        self.rim = _norm(np.sin(2 * np.pi * 1700 * t) * np.exp(-t * 140) + 0.4 * np.sin(2 * np.pi * 820 * t) * np.exp(-t * 90))
        t = _t(0.2)
        self.conga = _norm(np.sin(2 * np.pi * np.cumsum(240 + 60 * np.exp(-t * 60)) / SR) * np.exp(-t * 19))


def _bass(midi, sec, kind):
    t = _t(max(0.08, sec))
    f = float(_hz(midi))
    rel = np.minimum(1, np.maximum(0, (t[-1] - t) / 0.03))
    if kind == "logdrum":              # amapiano's log drum: a hard, woody hit that drops in pitch and growls
        fr = f * (1 + 0.55 * np.exp(-t * 34))
        ph = 2 * np.pi * np.cumsum(fr) / SR
        return np.tanh(2.2 * (np.sin(ph) + 0.35 * np.sin(2 * ph) * np.exp(-t * 14))) * np.exp(-t * 4.6) * rel
    if kind in ("808", "slide"):
        fr = f * (1 + 0.5 * np.exp(-t * 40)) * (2 ** (np.clip((t - sec * .6) / max(.05, sec * .3), 0, 1) * 5 / 12) if kind == "slide" else 1)
        return np.tanh(1.5 * np.sin(2 * np.pi * np.cumsum(fr * np.ones_like(t)) / SR)) * np.exp(-t * 1.6) * rel
    # a bass guitar: a plucked string, dark, with the finger's thump
    y = _pluck(midi, max(.25, sec), 0.05, int(midi)) * np.exp(-_t(max(.25, sec)) * 1.2)
    y = y + .7 * np.sin(2 * np.pi * f * _t(max(.25, sec))) * np.exp(-_t(max(.25, sec)) * 2.2)
    return (y / 1.5)[:len(t)] * rel[:len(y)]


def _piano(midi, sec, hard=.6):
    """A felt-hammered string: overtones slightly sharp, the high ones dying first, two strings beating softly."""
    t, f = _t(max(.3, sec) + .25), float(_hz(midi))
    out = np.zeros_like(t)
    for k in range(1, 11):
        fk = f * k * np.sqrt(1 + 0.0004 * k * k)
        if fk > 9000:
            break
        g = (k ** -(1.9 - .7 * hard)) * abs(np.sin(np.pi * k * .13)) * 2.4
        out += g * np.exp(-t * (1.1 + .55 * k + f / 500)) * (np.sin(2 * np.pi * fk * t + k) + .6 * np.sin(2 * np.pi * fk * 1.0009 * t + 2 * k))
    knock = _band(np.random.default_rng(int(midi)).standard_normal(len(t)), 200, 1800) * np.exp(-t * 90) * .10
    env = np.minimum(1, t / .003) * np.minimum(1, np.maximum(0, (sec + .22 - t) / .2))
    return (out / 2.2 + knock) * env


def _keys(notes, sec, kind):
    if kind in ("pulse", "stab", "offbeat", "arp"):
        out = sum(_piano(m, sec) for m in notes)
        return out / len(notes) ** .7
    t = _t(max(0.08, sec))
    out = np.zeros_like(t)
    for j, m in enumerate(notes):
        f = float(_hz(m))
        if kind == "organ":
            lesl = 1 + .0022 * np.sin(2 * np.pi * 5.6 * t + j)                # the turning speaker
            ph = 2 * np.pi * np.cumsum(f * lesl) / SR
            out += sum(np.sin(ph * h) * g for h, g in ((1, 1), (2, .5), (3, .28), (4, .14)))
        else:                          # strings, bowed softly by several players
            for d, r, p in ((0.9975, 4.9, j), (1.0, 5.4, 2 * j + 1), (1.0028, 5.9, j + 3)):
                ph = 2 * np.pi * np.cumsum(f * d * (1 + .003 * np.sin(2 * np.pi * r * t + p))) / SR
                out += sum(np.sin(h * ph + p * h) * h ** -1.7 for h in range(1, 6)) / 3
    env = np.minimum(1, t / (0.16 if kind != "organ" and kind != "skank" else 0.008)) * np.minimum(1, (t[-1] - t) / 0.06)
    return out * env / len(notes)


def _chord(name: str, key: int) -> list[int]:
    minor = name.endswith("m")
    root = key + int(name.rstrip("m"))
    return [root, root + (3 if minor else 4), root + 7] + ([root + 10] if minor else [])


def _pluck(midi, sec, bright=0.5, seed=1):
    """A plucked string (Karplus-Strong): guitar or kalimba-like, not a synth tone."""
    n, period = int(max(0.25, sec) * SR), SR / float(_hz(midi))
    p = max(2, int(period - 0.5))
    burst = _band(np.random.default_rng(seed).standard_normal(p * 3), None, 1500 + 5000 * bright, 1)[-p:]
    x = np.zeros(n)
    x[:p] = burst - burst.mean()
    a = np.zeros(p + 2)
    a[0], a[p], a[p + 1] = 1, -0.4975, -0.4975
    y = lfilter([1.0], a, x)
    return _norm(y) * np.minimum(1, (n - np.arange(n)) / (0.03 * SR))


def _wide(x, seed=1, much=.35):
    """One sound as two ears hear it in a room: the sides get slightly different early echoes."""
    rng = np.random.default_rng(seed)
    out = np.stack([x, x], 1)
    for side in (0, 1):
        for _ in range(5):
            d = int(rng.uniform(.004, .031) * SR)
            out[d:, side] += much * rng.choice([-1, 1]) * rng.uniform(.4, 1) * x[:-d]
    return out


def backing(style: str, sections: list[str], key: int, rng, s: dict | None = None) -> np.ndarray:
    """The music for these bars, in stereo: sections = "intro" / "verse" / "hook" / "outro" for each bar."""
    s = s or STYLES[style]
    bars, step = len(sections), 60 / s["bpm"] / 4
    size = int((bars * 16 * step + 1.2) * SR)
    drums, top, low, tune, air = (np.zeros(size) for _ in range(5))
    kit, swing = Kit(rng), s.get("swing", 0) * step
    afro = style in ("afrobeats", "amapiano", "afro-amapiano", "reggae", "highlife")

    def vary(p, chance, allowed):                          # this song's own version of a pattern
        p = list(p)
        for k in allowed:
            if p[k] == "." and rng.random() < chance:
                p[k] = "o"
        return "".join(p)
    busy = bool(s["hat"].strip("."))
    kick = {"verse": vary(s["kick"], 0.15 if busy else 0, (6, 7, 10, 14, 15)), "hook": vary(s["kick"], 0.3 if busy else 0, (3, 6, 7, 10, 14))}
    snare = {"verse": s["snare"], "hook": vary(s["snare"], 0.25 if busy else 0, (7, 9, 15))}
    conga = [np.roll(list(s.get("conga", "." * 16)), int(rng.choice([0, 0, 2, 4]))) for _ in range(2)]
    scale = s["scale"]
    # a bass line and a guitar / keys figure made up for this song: two bars each, answered by a second version
    steps = {"logdrum": [2, 3, 5, 6, 8, 10, 11, 13, 14, 15]}.get(s["bass"], [])
    logs = [sorted(rng.choice(steps, int(rng.integers(5, 8)), replace=False)) for _ in range(4)] if steps else []
    lmove = [[int(m) for m in rng.choice([0, 0, 0, 3 if scale is MINOR else 4, 7, -2, 12], 16)] for _ in range(4)]
    grid = [k for k in range(16) if k % 2 == 0 or (afro and k % 4 == 3)]
    lick = [[(int(k), int(rng.integers(0, 5)), float(rng.uniform(.6, 1))) for k in sorted(rng.choice(grid, int(rng.integers(4, 8)), replace=False))]
            for _ in range(2)]
    lick += [[(k, d if r < 4 else (d + 1) % 5, v) for r, (k, d, v) in enumerate(m)] for m in lick]
    made: dict = {}

    def once(tag, make):                                   # a note already played is not worked out again
        if tag not in made:
            made[tag] = make()
        return made[tag]
    for bar, part in enumerate(sections):
        home = part == "outro" or (bar + 2 == bars and sections[-1] == "outro")
        chord = _chord(("0m" if scale is MINOR else "0") if home else s["chords"][(bar - INTRO) % len(s["chords"])], key)
        hook, quiet = part == "hook", part in ("intro", "outro")
        nxt = sections[bar + 1] if bar + 1 < bars else "outro"
        turn = nxt != part or bar % 4 == 1

        def at(k, loose=0.004, b=bar):                     # a little human looseness
            return max(0.0, (b * 16 + k) * step + (swing if k % 2 else 0) + float(rng.normal(0, loose)))
        for k in range(16):
            v = {"x": 1.0, "o": 0.42}
            human = float(rng.uniform(0.86, 1.08))
            gone = nxt == "hook" and part != "hook" and k >= 12        # the drums drop out just before the hook lands
            if not quiet and not gone:
                a, b = kick["hook" if hook else "verse"][k], snare["hook" if hook else "verse"][k]
                if a in v:
                    _add(drums, at(k, 0.001), kit.kick, 0.95 * v[a] * human)
                if b in v:
                    _add(drums, at(k), kit.rim if afro else kit.snare, (0.42 if afro else .55) * v[b] * human)
            if s["hat"][k] in v and part != "intro":
                _add(top, at(k), kit.hat, 0.16 * v[s["hat"][k]] * human * (1 if hook else 0.8))
            if s.get("shaker"):
                _add(top, at(k), kit.shaker, (0.28 if k % 4 == 2 else 0.13) * human)
            if conga[bar % 2][k] == "x" and part != "intro":
                _add(drums, at(k), kit.conga, 0.34 * human)
        if s.get("roll") and bar % 2 and not quiet:
            for j in range(6):
                _add(top, at(14, 0) + j * step / 3, kit.hat, 0.07 + 0.02 * j)
        if turn and not quiet and busy and nxt != "hook":
            for j, k in enumerate(sorted(rng.choice([10, 11, 12, 13, 14, 15], 3, replace=False))):
                _add(drums, at(int(k)), kit.conga if afro else kit.snare, 0.28 + 0.1 * j)
        if part == "intro" and nxt != "intro" and busy:
            _add(drums, at(12), kit.snare, 0.3)
            _add(drums, at(14), kit.snare, 0.4)
        floor, kind = chord[0] - 12 if chord[0] - 12 >= 30 else chord[0], s["bass"]
        if kind == "logdrum":
            hits = [(k, 2.6, lmove[bar % 4][k]) for k in logs[bar % 4]]
        elif kind == "root8":
            hits = [(0, 3.4, 0), (4, 1.8, 0), (6, 1.8, 0), (8, 3.4, 0), (12, 1.8, 0), (14, 1.8, 7 if bar % 2 else 0)]
        elif kind == "bounce":
            hits = [(0, 2.6, 0), (3, 2.4, 0), (6, 1.8, 7), (8, 2.6, 0), (11, 2.4, 7 if bar % 2 else -5), (14, 1.8, 0)]
        elif kind == "walk":
            hits = [(0, 3, 0), (4, 1.8, 4 if not s["chords"][(bar - INTRO) % 4].endswith("m") else 3), (6, 1.8, 7), (8, 3, 0), (12, 1.8, 7), (14, 1.8, 9 if bar % 2 else 4)]
        elif kind == "long":
            hits = [(0, 15, 0)]
        else:
            hits = [(k, 5 if kind in ("808", "slide") else 2.6, 0) for k in range(16) if kick["verse"][k] == "x"]
        if part != "intro":
            for k, n, up in hits:
                _add(low, at(int(k)), once(("b", floor + up, n), lambda u=up, m=n: _bass(floor + u, m * step, kind)),
                     (0.52 if kind == "logdrum" else 0.46) * (1 if not quiet else 0.6))
        hi, kk = [m + 12 for m in chord], s["keys"]
        plan = {"pulse": [(k, 3.6) for k in (0, 4, 8, 12)], "stab": [(k, 2.4) for k in (0, 3, 6, 10)], "offbeat": [(k, 1.7) for k in (2, 6, 10, 14)],
                "skank": [(4, 1.2), (12, 1.2)], "pad": [(0, 16)], "organ": [(0, 7.6), (8, 7.6)], "guitar": []}.get(kk, [])
        for k, n in plan:
            _add(tune, at(k), once(("k", *hi, n), lambda m=n, h=tuple(hi): _keys(h, m * step, kk)),
                 {"pad": .13, "organ": .11, "skank": .15}.get(kk, .17) * (0.7 if s.get("rap") else 1) * float(rng.uniform(.85, 1.1)))
        if kk == "arp":                                    # broken chords on the piano, softly rising and falling
            tones = [chord[0], hi[0], hi[1], hi[2], hi[0] + 12, hi[2], hi[1], hi[0]]
            for j, m in enumerate(tones):
                _add(tune, at(2 * j, .007), once(("a", m), lambda m=m: _piano(m, 7 * step, .35)), (.26 if j == 0 else .19) * float(rng.uniform(.8, 1.1)))
        if kk == "guitar":                                 # two highlife guitars answering each other
            for j, k in enumerate((0, 2, 3, 6, 8, 10, 11, 14)):
                m = hi[(j * 2 + bar) % 3] + (12 if j in (2, 5) else 0)
                _add(tune, at(k, .004), once(("g", m, 0), lambda m=m: _pluck(m, 3 * step, .5, m)), .2 * float(rng.uniform(.8, 1.1)))
        if hook:
            _add(air, at(0), once(("p", *hi[:3]), lambda h=tuple(hi[:3]): _keys([m + 12 for m in h], 16 * step, "pad")), 0.06)
        if kk != "arp" and (not s.get("rap") or part == "intro"):
            for j, (k, d, g) in enumerate(lick[bar % 4]):
                m = key + 12 + scale[d % 5] + (12 if hook and j % 3 == 0 else 0)
                near = min((c + 12 * o for c in chord for o in (1, 2)), key=lambda q, m=m: abs(q - m)) if k % 4 == 0 else m
                _add(air, at(k, 0.006), once(("l", near), lambda m=near: _pluck(m, 3.5 * step, 0.55 if afro else 0.35, m)),
                     0.24 * g * (1 if part == "intro" else .8 if hook else 0.5))
    echo = np.zeros_like(air)
    d = int(3 * step * SR)
    echo[d:] = 0.28 * air[:-d]
    pump = np.ones(size)                                   # the music breathes with the kick
    if busy:
        k = np.abs(_band(np.where(np.abs(drums) > 0.55, 1.0, 0.0), None, 8, 1))
        pump = 1 - 0.3 * np.clip(k / 0.15, 0, 1)
    room = _room(size=.5, seed=9)
    centre = drums * 0.8 + low * pump
    sides = _wide(tune * pump, 3) * .8 + _wide(top, 4, .25)
    sides[:, 0] += (air * .85 + echo * .35) * pump
    sides[:, 1] += (air * .5 + echo) * pump
    wet = np.stack([fftconvolve(drums * .5 + tune + air, room[:, c])[:size] for c in (0, 1)], 1)
    return _limit(_shelf(centre[:, None] + sides + .09 * wet, 7000, 0.65), 0.8)


def _room(size=1.0, seed=5):
    """What a small room adds: a few early echoes and a soft, darker tail; different at each ear."""
    rng = np.random.default_rng(seed)
    n = int(SR * 1.3 * size)
    t = np.arange(n) / SR
    out = np.stack([_band(rng.standard_normal(n), 220, 4200) * np.exp(-t * 5.2 / size) * np.minimum(1, np.maximum(0, (t - .012) / .03)) for _ in (0, 1)], 1)
    out /= np.sqrt((out ** 2).sum(0))
    for c in (0, 1):
        for _ in range(5):
            out[int(rng.uniform(.009, .045) * SR), c] += rng.uniform(.1, .3) * rng.choice([-1, 1])
    return out


def _shelf(x, freq, gain):
    """Turn everything above `freq` down (gain < 1) or up, gently."""
    b, a = butter(1, freq / (SR / 2), "low")
    low = lfilter(b, a, x, axis=0)
    return low + (x - low) * gain


# ── words onto beats and notes ──
class Plan:
    """One line of the song before it's sung: which 16th each syllable lands on, how long the last is held, and the notes."""

    def __init__(self, part: str, text: str, rap: bool):
        self.part, self.text, self.rap = part, text, rap
        self.words = re.findall(r"[^\W_]+(?:['’][^\W_]+)*", text)
        self.counts = [vocal.syllables(w) for w in self.words]
        self.stress = [v for w in self.words for v in vocal.stresses(w)]
        self.ends = [i == c - 1 for c in self.counts for i in range(c)]          # the last syllable of its word?
        clean = [bool(re.search(re.escape(w) + r"\s*[,;:.!?—-]", text)) for w in self.words]
        self.pause = [p and i == c - 1 for c, p in zip(self.counts, clean) for i in range(c)]
        self.bars, self.bar, self.final = 1, 0, False                           # final: the song's last line
        self.slots: list[int] = []
        self.midi: list[int] = []
        self.hold = 4
        self.runs: list[tuple[float, int]] = []


def _place(p: Plan, s: dict, step: float, old: list[list[int]], rng) -> list[int]:
    """The best place for every syllable: stressed ones on strong beats, the style's own spacing, and the rhythm of the line before
    kept where it fits (that's what makes it a tune and not talk)."""
    size, n, rap = p.bars * 16, len(p.stress), p.rap
    on = [0.0 if c == "." else int(c) / 9 for c in s["on"]]
    gaps, most = s["gaps"], 7 if not rap else 5
    last_ok = size - (3 if rap else 6)
    if n > last_ok * .7:
        last_ok = size - 2
    first = -3 if n > 2 and p.stress[0] < .5 else 0
    aim = size * (.8 if rap else .60)                                            # where the last syllable falls: room to hold it, then to breathe
    span = range(first, last_ok + 1)
    small = 0.115 if rap else 0.15                                               # nobody sings syllables quicker than this
    before = [set(o) for o in old]

    def here(i, k):
        w, st = on[k % 16], p.stress[i]
        c = -1.5 * w * st + .75 * w * (1 - st) + (.35 if on[k % 16] == 0 else 0) + (.45 if k < 0 and st > .5 else 0)
        c -= .5 if any(k in o for o in before) else 0
        if i == n - 1:
            c += .006 * abs(k - aim) ** 1.5
        return c
    best = {k: (here(0, k) + .16 * abs(k), None) for k in range(first, min(5, last_ok) + 1)}
    trail = [best]
    for i in range(1, n):
        now = {}
        for k in span:
            top = None
            for d in range(1, most + 1):
                if k - d not in best:
                    continue
                c = best[k - d][0] + gaps.get(d, .35 + .16 * d)
                if d * step < small:
                    c += 6 * (small - d * step) / small + .6
                if d > 3 and not p.ends[i - 1]:
                    c += .5                                                      # a word is not pulled apart
                if p.pause[i - 1]:
                    c += .5 * max(0, 3 - d)
                if rap and d * step > .36 and not p.pause[i - 1]:
                    c += .5
                if top is None or c < top[0]:
                    top = (c, k - d)
            if top is not None:
                now[k] = (top[0] + here(i, k), top[1])
        if not now:
            break
        best = now
        trail.append(best)
    if len(trail) < n:                                                           # far too many words for the bars: one after another
        return [int(round(i * (size - 1) / n)) for i in range(n)]
    k = min(best, key=lambda q: best[q][0])
    out = [k]
    for row in reversed(trail):
        if row[k][1] is not None:
            k = row[k][1]
            out.append(k)
    return out[::-1]


def _motifs(rng, hook: bool) -> dict[str, list[int]]:
    """The tune of a section, in steps of the scale for every eighth note of two bars: a call, an answer, and a way home. The second
    bar repeats the first a step higher or lower, as most tunes people remember do."""
    lo, hi = (2, 6) if hook else (0, 4)
    d = [int(rng.integers(3, 6)) if hook else int(rng.integers(1, 4))]
    slope = rng.choice([1, -1])
    for i in range(7):
        want = slope if i < 4 else -slope                                        # an arch (or a valley)
        d.append(int(np.clip(d[-1] + rng.choice([0, want, -want, 2 * want], p=[.36, .40, .14, .10]), lo, hi)))
    move = int(rng.choice([-1, 1]))
    if min(d) + move < lo - 1 or max(d) + move > hi + 1:
        move = -move
    again = [v + move for v in d]
    other = d[:4] + [int(np.clip(v + rng.choice([1, 2]), lo, hi)) for v in d[4:]]
    top = max(again[:4])
    home = [int(round(v)) for v in np.linspace(top, 1 if not hook else 3, 8)]
    return {"call": d + again, "answer": d + other, "home": d[:6] + [d[5], d[6]] + home}


def _dull(lines: list[list[int]], key: int, hook: bool) -> float:
    """How far these lines are from tunes people sing back: mostly steps, a leap or two that is answered, notes that repeat but don't
    get stuck, about an octave from bottom to top, the highest place reached once, a hook that sits above the verse."""
    bad = 0.0
    for m in lines:
        d = np.diff(m)
        n = max(1, len(d))
        size = max(m) - min(m)
        bad += .25 * max(0, 5 - size) + .3 * max(0, size - 10)
        bad += 2.5 * max(0, float(np.mean(d == 0)) - .34) + 1.2 * float(np.sum(np.abs(d) > 7)) + 1.5 * max(0, float(np.mean(np.abs(d) > 4)) - .22)
        bad += .8 * sum(1 for a, b, c in zip(d, d[1:], d[2:]) if a == b == c == 0) + .5 * max(0, 4 - len(set(m)))
        bad += .4 * sum(1 for a, b in zip(d, d[1:]) if abs(a) > 4 and a * b > 0) + .5 * max(0, m.count(max(m)) / n - .4)
        bad += .25 * abs(float(np.mean(m)) - key - (8.5 if hook else 4))
    return bad / max(1, len(lines))


def _set_tune(p: Plan, motif: list[int], kind: str, s: dict, key: int, rng):
    """The notes for a line: the section's tune at each syllable's place, long and strong notes on notes of the chord."""
    scale, hook = s["scale"], p.part == "hook"

    def note(deg): return key + scale[deg % 5] + 12 * (deg // 5)

    def in_chord(m, bar, near=4):
        name = ("0m" if scale is MINOR else "0") if p.final and bar == p.bars - 1 else s["chords"][(p.bar - INTRO + bar) % len(s["chords"])]
        tones = {t % 12 for t in _chord(name, 0)[:3]}
        okay = {q % 12 for q in scale} & tones or tones
        return min((q for q in range(m - near, m + near + 1) if (q - key) % 12 in okay), key=lambda q: abs(q - m) + (.1 if q > m else 0), default=m)
    out, n = [], len(p.slots)
    for i, k in enumerate(p.slots):
        deg = motif[(max(k, 0) // 2) % len(motif)] - (1 if k < 0 else 0)
        m = note(deg)
        gap = (p.slots[i + 1] if i + 1 < n else k + 8) - k
        if gap >= 4 or (k % 8 == 0 and p.stress[i] > .5):
            m = in_chord(m, max(k, 0) // 16)
        if out and abs(m - out[-1]) > 7:
            m += 12 if m < out[-1] else -12
        out.append(int(m))
    lastbar = max(p.slots[-1], 0) // 16
    if kind == "home":
        homes = [key, key + 12] if hook else [key]
        out[-1] = min(homes, key=lambda q: abs(q - out[-1]))
        if n > 2 and abs(out[-2] - out[-1]) > 4:
            out[-2] = note(1) if out[-1] == key else note(4)
        out[-1] = in_chord(out[-1], lastbar, 3)
    else:
        out[-1] = in_chord(out[-1], lastbar)
    p.midi = [m - 12 if m > key + 14 else m for m in out]
    p.runs = []
    if rng.random() < s.get("runs", 0):                                          # sliding through neighbouring notes into the last one
        steps = [note(d) for d in range(-2, 9)]
        at = int(np.argmin([abs(q - p.midi[-1]) for q in steps]))
        up, down = steps[min(at + 1, 10)], steps[max(at - 1, 0)]
        p.runs = [up, p.midi[-1]] if rng.random() < .5 else [up, p.midi[-1], down, p.midi[-1]]


def _fit(p: Plan, take: vocal.Take, words: list, s: dict, step: float, rng) -> list[vocal.Note]:
    """The plan for this recording: one Note for each syllable really heard in it."""
    heard, n = take.syls, len(p.slots)
    if len(words) == len(p.words):                                               # word by word
        begin = np.concatenate([[0], np.cumsum(p.counts)]).astype(int)
        got = [0] * len(words)
        for y in heard:
            got[y.word] += 1
        seen, at = [0] * len(words), []
        for y in heard:
            c = p.counts[y.word]
            at.append(begin[y.word] + min(c - 1, int(seen[y.word] * c / max(1, got[y.word]))))
            seen[y.word] += 1
    else:
        at = [min(n - 1, int(j * n / len(heard))) for j in range(len(heard))]
    swing, late = s.get("swing", 0) * step, s.get("late", 0)

    def when(k):
        i = int(np.floor(k))
        return k * step + (swing if i % 2 else 0) + late
    slots, drift, notes = [], 0.0, []
    for j, i in enumerate(at):                                                   # a syllable heard twice shares its place
        same = [q for q in range(len(at)) if at[q] == i]
        end = p.slots[i + 1] if i + 1 < n else p.slots[i] + p.hold
        slots.append(p.slots[i] + (end - p.slots[i]) * same.index(j) / len(same) * (.6 if i + 1 == n else 1))
    for j, i in enumerate(at):
        drift = .6 * drift + float(rng.normal(0, .006 if not p.rap else .008))
        t = when(slots[j]) + float(np.clip(drift, -.018, .018))
        strong = s["on"][int(slots[j]) % 16]
        accent = p.stress[i] * (0 if strong == "." else int(strong) / 9)
        end = when(slots[j + 1]) if j + 1 < len(at) else when(p.slots[-1] + p.hold)
        note = vocal.Note(t, max(.08, end - t), None if p.rap else p.midi[i], accent)
        y = heard[j]
        said = ((heard[j + 1].v if j + 1 < len(heard) else y.z) - y.v) / SR
        if j + 1 < len(at) and y.last:
            if p.rap and end - t > (1.35 if p.pause[i] else 1.9) * said:                                  # rap: words aren't dragged, there's a gap instead
                note.rest, note.long = True, min(end - t - .03, 1.3 * said)
            elif not p.rap and (p.pause[i] and end - t > .45 or end - t > 5.5 * step and end - t > 1.0):
                note.rest, note.long = True, end - t - max(.16, min(.4, .25 * (end - t)))
        if p.rap and j + 1 == len(at):
            note.long = min(note.long, 1.3 * said + .05)
        notes.append(note)
    if p.runs and not p.rap and notes[-1].long > .75:
        gap = float(np.clip(step * 1.05, .13, .19))
        lead = min(.30, notes[-1].long * .3)
        final = notes[-1].midi
        notes[-1].midi = p.runs[0]
        notes[-1].runs = [(lead + gap * q, m) for q, m in enumerate(p.runs[1:])]
        if notes[-1].long < lead + gap * len(p.runs) + .25:
            notes[-1].midi, notes[-1].runs = final, ()
    return notes


# ── the voice in the mix ──
def _polish(v: np.ndarray, sung: bool, level=0.15) -> np.ndarray:
    """A close, warm voice: even loudness, sharp S sounds held back, and for singing a little of the ring (about 2.8 kHz) trained voices have."""
    v = _band(v, 85)
    on = np.sqrt(np.maximum(_band(v * v, None, 12, 1), 0))
    usual = float(np.sqrt(np.mean(v[on > .25 * on.max()] ** 2))) if on.max() > 0 else 1.0
    v = v / max(usual, 1e-6)
    lev = np.sqrt(np.maximum(_band(v * v, None, 7, 1), 1e-6))
    v = v * np.minimum(1.35, (1 / np.maximum(lev, .25)) ** .38)
    if sung:
        v = v + .22 * _band(v, 2300, 3300) - .12 * _band(v, 3600, 5200)
    ess = _band(v, 5000, 10800)
    el = np.sqrt(np.maximum(_band(ess * ess, None, 45, 1), 0))
    v = v - ess * np.clip(1 - 0.20 / np.maximum(el, 1e-6), 0, 0.65)
    v = v + 0.12 * _band(v, 130, 320)
    return _limit(v * level, .55)


def _pan(x, where):
    """-1 = left, 1 = right."""
    a = (where + 1) * np.pi / 4
    return np.stack([x * np.cos(a), x * np.sin(a)], 1) * 1.2


def _performed(p: Plan, take: vocal.Take, notes: list[vocal.Note], s: dict, rng) -> tuple[list, tuple[float, np.ndarray]]:
    """The line sung, with whoever sings along: ([(start, stereo sound, how much of it goes to the room)], (start, the lead alone))."""
    how, sung = s.get("voice", {}), not p.rap
    t0, lead = vocal.sing(take, notes, rng, how)
    dry = lead
    lead = _polish(lead, sung)
    out = [(t0, np.stack([lead, lead], 1) * .85, 1.0)]

    def also(shift_midi, size, late, where, gain, only=None):
        loose = [vocal.Note(n.at + late + float(rng.normal(0, .007)), n.long, None if n.midi is None else shift_midi(n.midi), n.accent * .6, n.rest,
                            [(a, shift_midi(m)) for a, m in n.runs]) for n in notes]
        ta, y = vocal.sing(take, loose, rng, how, size)
        y = _shelf(_polish(y, sung), 4200, .6)
        if only is not None:
            k = int((only - ta) * SR)
            y[:max(0, k)] = 0
            y[max(0, k):max(0, k) + 200] *= np.linspace(0, 1, len(y[max(0, k):max(0, k) + 200]))
        out.append((ta, _pan(y, where) * gain, 1.8))
    choir = s.get("choir") if p.part == "hook" else ""
    if p.rap:
        if len(notes) > 3:                                                       # the rhyme is said twice, as on a record
            also(None, 1.02, .012, -.55, .17, notes[-2].at - .07)
            also(None, .975, .018, .55, .17, notes[-2].at - .07)
    elif choir:
        key = min(p.midi)
        scale = sorted({(m - key) % 12 for m in p.midi} | {(q + p.key - key) % 12 for q in s["scale"]})
        ladder = [key + 12 * o + q for o in range(-2, 4) for q in scale]

        def up(k): return lambda m: next((q for q in ladder if q >= m + k), m)
        def down(k): return lambda m: next((q for q in reversed(ladder) if q <= m - k), m)
        if choir == "double":
            also(lambda m: m, .985, .012, -.6, .24)
            also(lambda m: m, 1.02, .02, .6, .24)
        elif choir == "third":
            also(up(3), .98, .012, .5, .22)
            also(lambda m: m, 1.02, .018, -.5, .22)
        else:
            also(up(3), .97, .015, -.7, .20)
            also(up(7), .95, .024, .7, .15)
            also(down(4), 1.045, .02, .3, .20)
    return out, (t0, dry)


def _sections(lyrics: str) -> list[tuple[str, str]]:
    """[(verse|hook, line)]; [Hook], (Chorus): etc. are directions, not words to sing."""
    out, part = [], "verse"
    for ln in re.split(r"\n+|(?<=\S)\s+/\s+", lyrics):
        ln = re.sub(r"[*_#>`\"]", "", ln).strip()
        # a title is in brackets, or stands alone ("Verse 2:"); "Bridge over the river" is a line to sing
        tag = re.fullmatch(r"[\[(]\s*(intro|verse|hook|chorus|bridge|outro|pre-?chorus|refrain)\b[^\])]*[\])]?:?|(intro|verse|hook|chorus|bridge|outro|pre-?chorus|refrain)\s*\d*\s*:?", ln, re.I)
        if tag:
            part = "hook" if (tag[1] or tag[2]).lower() in ("hook", "chorus", "refrain") else "verse"
        elif re.search(r"\w", ln):
            out.append((part, re.sub(r"\[[^\]]*\]", "", ln).strip()))
    return [(p, ln) for p, ln in out if re.search(r"\w", ln)][:24]


_hum: dict[str, vocal.Take | None] = {}


class Song:
    """A song worked out from its words. `play` makes it, piece by piece; `orders` is what the voice has to say, and how."""

    def __init__(self, lyrics: str, style: str, delivery: str = "auto", beatbox: bool = False, low: bool = False, like: dict | None = None):
        self.style, self.beatbox = style_name(style), beatbox
        s, like = dict(STYLES[self.style]), dict(like or {})                     # like: what an artist does differently (songs.py)
        lift = max(-3, min(3, int(like.pop("key", 0))))
        s["voice"] = {**s.get("voice", {}), **{k: like.pop(k) for k in ("vib", "scoop", "fall") if k in like}}
        s.update(like)
        self.s = s
        self.step = 60 / s["bpm"] / 4
        self.rng = np.random.default_rng(zlib.crc32(f"{self.style}|{lyrics}".encode()))
        self.key = 45 + int(self.rng.integers(0, 4)) - (4 if low else 0) + lift         # tunes sit where this voice is at ease (A2 to D4)
        self.plans: list[Plan] = []
        self._compose(_sections(lyrics), delivery)
        bar = self.plans[-1].bar + self.plans[-1].bars if self.plans else 0
        if self.plans:
            self.sections = ["intro"] * INTRO + [p.part for p in self.plans for _ in range(p.bars)] + ["outro"]
        else:                                                                    # only a beat
            self.sections = ["intro"] + ["verse"] * 5 + ["hook"] * 4 + ["verse"] * 2 + ["hook"] * 4 + ["outro"]
        self.vamp: np.ndarray | None = None
        self.missing = 0                                                         # lines the voice couldn't say: the music plays on without them
        self.alone = False                                                       # True: lines fetched together no longer count (another voice took over)
        self.about = {"style": self.style, "bpm": s["bpm"], "lines": len(self.plans), "notes": [], "key": self.key, "bars": bar}
        self.orders = self._orders()

    def _compose(self, lines, delivery):
        s, rng, step = self.s, self.rng, self.step
        seen, rhythms, count, bar = {}, {}, {}, INTRO
        for i, (part, text) in enumerate(lines):
            rap = delivery == "rap" or (delivery == "auto" and bool(s.get("rap")) and part != "hook")
            p = Plan(part, text, rap)
            p.key = self.key
            n = len(p.stress)
            if rap:
                p.bars = 1 if n * max(1.0, .135 / step) <= 14 else 2
            else:
                p.bars = 1 if n <= 3 and s["bpm"] < 90 else 2 if n <= 15 else 3
            if i and lines[i - 1][0] != part:
                count[part] = 0
            k = count[part] = count.get(part, 0) + 1
            kind = "home" if k % 4 == 0 or i + 1 == len(lines) or lines[i + 1][0] != part else ("call", "answer")[(k - 1) % 2]
            p.bar = bar
            twin = seen.get((part, text.lower()))
            if twin is not None and twin.bars == p.bars:                         # the hook comes back as it was
                p.slots = list(twin.slots)
            else:
                old = rhythms.setdefault((part, rap), [])
                p.slots = _place(p, s, step, old[-2:], rng)
                old.append(p.slots)
                seen[(part, text.lower())] = p
            p.kind, p.final = kind, i + 1 == len(lines)
            bar += p.bars
            self.plans.append(p)
        for part in ("verse", "hook"):                                           # several tunes are tried; the one that sings best is kept
            mine = [p for p in self.plans if p.part == part and not p.rap]
            once = list({p.text.lower(): p for p in reversed(mine)}.values())[:6]
            best = None
            for _ in range(40 if mine else 0):
                m = _motifs(rng, part == "hook")
                for p in once:
                    _set_tune(p, m[p.kind], p.kind, s, self.key, rng)
                bad = _dull([p.midi for p in once if len(p.midi) > 2], self.key, part == "hook")
                if best is None or bad < best[0]:
                    best = (bad, m)
            done = {}
            for p in mine:
                if (p.text.lower(), p.final) in done:
                    p.midi, p.runs = done[p.text.lower(), p.final]
                    continue
                _set_tune(p, best[1][p.kind], p.kind, s, self.key, rng)
                done[p.text.lower(), p.final] = p.midi, p.runs
        for p, q in zip(self.plans, self.plans[1:] + [None]):                    # hold the last note, but leave time to breathe
            room = p.bars * 16 - p.slots[-1] + (q.slots[0] if q else 6) - .55 / step
            p.hold = float(np.clip(room, 1.2, 10 if not p.rap else 3))

    def _orders(self) -> list[tuple[list[str], int, int]]:
        """[(lines, speed %, pitch in Hz)]: the voice speaks close to how it will sing, so little has to be bent."""
        out, done = [], set()
        for kind in dict.fromkeys((p.part, p.rap) for p in self.plans):
            mine = [p for p in self.plans if (p.part, p.rap) == kind]
            gaps = [np.mean(np.minimum(np.diff(p.slots), 5)) * self.step for p in mine if len(p.slots) > 1] or [.25]
            pace = 0.225 / float(np.mean(gaps)) * (1.0 if kind[1] else 1.06)
            rate = int(np.clip(round((pace - 1) * 20) * 5, -10 if kind[1] else -50, 30))
            goal = float(_hz(np.mean([m for p in mine for m in p.midi]))) if not kind[1] else 128.0
            pitch = int(np.clip(round((goal * .97 - 120) / 5) * 5, 0, 75))
            some = [t for t in dict.fromkeys(p.text for p in mine) if t not in done]
            done |= set(some)
            for p in mine:
                p.order = (rate, pitch)
            cuts = ([0, 1] if not out else [0]) + list(range(3 if not out else 2, len(some), 2)) + [len(some)]
            out += [(some[a:b], rate, pitch) for a, b in zip(cuts, cuts[1:]) if some[a:b]]           # the first line alone: it's needed first
        first = {p.text: i for i, p in reversed(list(enumerate(self.plans)))}
        return sorted(out, key=lambda o: first[o[0][0]])

    def play(self, speak, speak_all=None, stopped=lambda: False):
        """Makes the song: yields stereo pieces (float, SR), each finished, so playing can start with the first.
        `speak(text, rate, pitch)` -> (audio, [(start, end, word)]) or None; `speak_all(lines, rate, pitch)` -> {line: the same}."""
        s, step, rng = self.s, self.step, self.rng
        bar_s = 16 * step
        with ThreadPoolExecutor(3) as pool:
            asked = {}
            for lines, rate, pitch in self.orders:
                job = pool.submit(speak_all, lines, rate, pitch) if speak_all else None
                asked.update({ln: job for ln in lines})
            if self.beatbox:
                from . import mouth
                try:                                                             # its own voice hums the bass
                    hum = _hum.get("take")
                    if hum is None:
                        said = speak("Doom, doom, doom, doom.", -20, 0)
                        hum = vocal.Take(*said) if said else None
                        if not self.alone:
                            _hum["take"] = hum                                   # fetched once, then kept
                except Exception as e:
                    log.info("beatbox without a hum: %s", e)
                    hum = None
                music = mouth.beat(self.style, self.sections, self.key, s, rng, hum)
            else:
                music = backing(self.style, self.sections, self.key, rng, s)
            on = np.sqrt(np.mean(music[int(INTRO * bar_s * SR):] ** 2))
            music = music * ((.082 if self.plans else .14) / max(1e-6, float(on)))
            if not self.plans:
                yield _finish(music)
                return
            self.vamp = _finish(music[:int(INTRO * bar_s * SR)], fade=False)     # the band can already play this round and round
            k = 240
            self.vamp[-k:] *= np.linspace(1, 0, k)[:, None]
            vox = np.zeros((len(music) + 2 * SR, 2))
            self.dry = np.zeros(len(music))
            room = _room(1.0 if s["bpm"] > 85 or s.get("rap") else 1.35)
            wet = .04 if self.plans[0].rap else .08 if s["bpm"] > 85 else .10
            takes, done, end = {}, 0, 0.0
            for i, p in enumerate(self.plans):
                if stopped():
                    return
                got = takes.get(p.text)
                if got is None:
                    try:
                        said = (asked[p.text].result() or {}).get(p.text) if asked.get(p.text) and not self.alone else None
                        said = said or speak(p.text, *p.order)
                        got = takes[p.text] = (vocal.Take(*said), said[1]) if said else False
                    except Exception as e:
                        log.info("a line couldn't be sung (%s: %s)", type(e).__name__, str(e)[:120])
                        got = takes[p.text] = False
                self.missing += not got
                t0 = p.bar * bar_s
                if got and got[0].syls:                                          # (else the music plays on without this line)
                    notes = _fit(p, got[0], got[1], s, step, rng)
                    layers, (at, dry) = _performed(p, got[0], notes, s, rng)
                    _add(self.dry, t0 + at, dry)
                    begin = t0 + at
                    if begin - end > .42 or not i:                               # breathe in first
                        sec = float(np.clip(begin - end - .08, .2, .38 if not p.rap else .24))
                        air = vocal.breath(sec, rng) * (.05 if not p.rap else .04)
                        layers.append((at - sec - .02, np.stack([air, air], 1), .3))
                    for a, y, send in layers:
                        _add(vox, t0 + a, y)
                        for c in (0, 1):
                            _add(vox[:, c], t0 + a, fftconvolve(y.mean(1), room[:, c]) * wet * send)
                    end = t0 + notes[-1].at + notes[-1].long
                    for n in notes:
                        pts = [(0.0, n.midi)] + list(n.runs)
                        stops = [q[0] for q in pts[1:]] + [n.long]
                        self.about["notes"] += [(t0 + n.at + a, b - a, m) for (a, m), b in zip(pts, stops)]
                nxt = self.plans[i + 1] if i + 1 < len(self.plans) else None
                upto = len(music) if nxt is None else int((nxt.bar * bar_s + min(0, nxt.slots[0]) * step - .85) * SR)
                if upto - done > SR // 2 or nxt is None:
                    a = max(0, done - SR // 2)
                    b = min(len(music), upto + 600)
                    loud = np.sqrt(np.maximum(_band((vox[a:b] ** 2).mean(1), None, 4, 1), 0))
                    duck = 1 - 0.36 * np.clip(loud / 0.10, 0, 1)                 # the music makes room for the words
                    part = _finish(vox[a:b] + music[a:b] * duck[:, None], fade=nxt is None)
                    yield part[done - a:upto - a]
                    done = upto


def _finish(mix, fade=True):
    mix = _limit(np.tanh(mix * 1.55 * .75) / .75, 0.9)
    if fade:
        k = min(len(mix), int(SR * 1.3))
        mix[-k:] *= np.linspace(1, 0, k)[:, None]
    return mix


def render(lyrics: str, style: str, speak, delivery: str = "auto", beatbox: bool = False, speak_all=None) -> tuple[np.ndarray, dict]:
    """The whole song at once (stereo float, SR) and what's in it."""
    song = Song(lyrics, style, delivery, beatbox)
    parts = list(song.play(speak, speak_all))
    song.about["dry"] = getattr(song, "dry", None)
    return np.concatenate(parts), song.about
