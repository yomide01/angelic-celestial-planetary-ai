"""Junior's singing voice: real notes, real rhythm, over a beat in the style asked for. Also rap and beatboxing.

First choice: `studio`, an open music model (ACE-Step, free on Hugging Face within a small daily allowance) that makes the
whole song. When that isn't available, Junior sings by itself: the usual voice speaks each line, every word is cut into
syllables, and Praat's overlap-add moves the RECORDED voice onto notes and into time (it is never rebuilt from numbers,
which is what makes a voice sound electronic). Rap keeps the natural tune of speech and only locks it to the beat. Beats are
arranged here with numpy, differently for every song; the beatbox is cut from the voice.
"""
from __future__ import annotations

import logging
import re
import zlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy.ndimage import maximum_filter1d, uniform_filter1d
from scipy.signal import butter, fftconvolve, lfilter

log = logging.getLogger("junior.singer")
SR = 24000
HOP = 0.005            # seconds per WORLD frame
MAJOR, MINOR = [0, 2, 4, 7, 9], [0, 3, 5, 7, 10]       # pentatonic: every note fits the chords

# bpm; scale; chords (semitones from the key, one per bar); the rhythm syllables fall in (16ths); drums on 16 steps
# (x = hit, o = soft); how the bass and the chords are played; how it's performed by default
STYLES: dict[str, dict] = {
    "pop": dict(bpm=104, scale=MAJOR, chords=["0", "7", "9m", "5"], flow=[2, 2, 4, 2, 2, 4], kick="x.......x.x.....", snare="....x.......x...",
                hat="x.x.x.x.x.x.x.x.", bass="root8", keys="pulse"),
    "hiphop": dict(bpm=88, scale=MINOR, chords=["0m", "0m", "8", "7m"], flow=[1, 1, 2, 1, 1, 2], kick="x..x......xx....", snare="....x.......x..o",
                   hat="x.x.x.xox.x.x.xo", bass="kick", keys="stab", swing=0.16, rap=True),
    "trap": dict(bpm=70, scale=MINOR, chords=["0m", "0m", "8", "7m"], flow=[1, 1, 1, 1, 2, 2], kick="x.....x...x.....", snare="........x.......",
                 hat="xoxoxoxoxoxoxoxo", roll=True, bass="808", keys="pad", rap=True),
    "drill": dict(bpm=71, scale=MINOR, chords=["0m", "8", "0m", "7m"], flow=[1, 1, 2, 1, 1, 2], kick="x..x....x.....x.", snare="......x.......x.",
                  hat="x..x..x.x..x..x.", roll=True, bass="slide", keys="pad", rap=True),
    "afrobeats": dict(bpm=104, scale=MAJOR, chords=["0", "9m", "5", "7"], flow=[3, 3, 2, 3, 3, 2], kick="x..o....x..o....", snare="...x..x.....x...",
                      hat="..x...x...x...x.", shaker=True, conga=".x..x..x.x..x.xx", bass="bounce", keys="offbeat"),
    "amapiano": dict(bpm=112, scale=MINOR, chords=["0m", "0m", "5m", "8"], flow=[2, 3, 3, 2, 3, 3], kick="x...x...x...x...", snare="....o.......o..o",
                     hat="..x...x...x...x.", shaker=True, conga="..x..x....x..x..", bass="logdrum", keys="stab"),
    "afro-amapiano": dict(bpm=110, scale=MINOR, chords=["0m", "8", "3", "10"], flow=[3, 3, 2, 3, 3, 2], kick="x...x...x...x...", snare="...x..x....x..x.",
                          hat="..x...x...x...x.", shaker=True, conga="x..x..x...x.x...", bass="logdrum", keys="offbeat"),
    "rnb": dict(bpm=74, scale=MINOR, chords=["8", "10", "0m", "3"], flow=[2, 1, 1, 2, 2], kick="x.....x..x......", snare="....x.......x...",
                hat="x.xox.x.x.xox.xo", bass="808", keys="pad", swing=0.1),
    "gospel": dict(bpm=78, scale=MAJOR, chords=["0", "5", "9m", "7"], flow=[2, 2, 2, 2, 4], kick="x.......x.......", snare="....x.......x...",
                   hat="x.x.x.x.x.x.x.x.", bass="root8", keys="organ"),
    "reggae": dict(bpm=76, scale=MAJOR, chords=["0", "5", "0", "7"], flow=[2, 2, 3, 1, 2, 2], kick="........x.......", snare="........x.......",
                   hat="x.x.x.x.x.x.x.x.", bass="bounce", keys="skank"),
    "ballad": dict(bpm=70, scale=MAJOR, chords=["0", "7", "9m", "5"], flow=[2, 2, 4, 2, 2, 4], kick="x.......x.......", snare="............o...",
                   hat="....o.......o...", bass="long", keys="arp"),
    "lullaby": dict(bpm=66, scale=MAJOR, chords=["0", "5", "0", "7"], flow=[4, 2, 2, 4], kick="................", snare="................",
                    hat="................", bass="long", keys="arp"),
}
ALIASES = {"happy": "pop", "sad": "ballad", "slow": "ballad", "calm": "lullaby", "soft": "lullaby", "love": "rnb", "rap": "hiphop",
           "hip-hop": "hiphop", "hip hop": "hiphop", "boom bap": "hiphop", "afro": "afrobeats", "afrobeat": "afrobeats",
           "afropop": "afrobeats", "afro amapiano": "afro-amapiano", "afropiano": "afro-amapiano", "piano": "amapiano", "r&b": "rnb",
           "worship": "gospel", "praise": "gospel", "highlife": "afrobeats", "dancehall": "reggae", "birthday": "pop"}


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
    """Turn loud moments down smoothly (no clipping, so nothing sounds distorted)."""
    n = int(0.012 * SR)
    gain = np.minimum(1.0, top / np.maximum(maximum_filter1d(np.abs(x), 2 * n + 1), 1e-9))
    return x * uniform_filter1d(gain, n)


def _norm(x, peak=1.0):
    return x * (peak / max(1e-9, float(np.abs(x).max())))


def _add(track, at: float, sound, gain=1.0):
    i = int(at * SR)
    if 0 <= i < len(track):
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
        t = _t(0.25)
        self.open = _norm(_band(n(len(t)), 6500) * np.exp(-t * 14))
        t = _t(0.07)
        self.shaker = _norm(_band(n(len(t)), 4500, 9500) * np.sin(np.pi * np.minimum(1, t / 0.07)) ** 2)
        t = _t(0.05)
        self.rim = _norm(np.sin(2 * np.pi * 1700 * t) * np.exp(-t * 140) + 0.4 * np.sin(2 * np.pi * 820 * t) * np.exp(-t * 90))
        t = _t(0.2)
        self.conga = _norm(np.sin(2 * np.pi * np.cumsum(240 + 60 * np.exp(-t * 60)) / SR) * np.exp(-t * 19))


class Mouth:
    """Beatbox sounds cut from Junior's own voice: B (kick), K / Pf (snare), Ts (hi-hat) and a hummed bass."""

    def __init__(self, speak):
        import pyworld as pw
        self.pw = pw
        boom, kah, cats, hum = (speak(w) for w in ("Boom.", "Kah!", "Cats.", "Doom."))

        def cut(s, a, b):
            x, words = s
            t0, t1 = words[0][0], words[-1][1]
            return np.ascontiguousarray(x[int((t0 + a * (t1 - t0)) * SR):int((t0 + b * (t1 - t0) + 0.04) * SR)], np.float64)
        self.kick = self._drop(cut(boom, 0, 0.6), 0.17, 190, 52, 0.25)
        k = self._drop(cut(kah, 0, 0.55), 0.13, 210, 150, 1.0)              # breath only: a spat "k"
        self.snare = _norm(k + 0.5 * _band(k, 2500, 8000))
        x = cut(cats, 0.4, 1.0)
        hiss = _band(x, 4000, 11000)
        lev = np.convolve(hiss ** 2, np.ones(480) / 480, "same")
        i = max(0, int(np.argmax(lev)) - 900)
        ts = hiss[i:i + int(0.16 * SR)]
        self.open = _norm(ts * np.exp(-np.arange(len(ts)) / SR * 9))
        self.hat = _norm(ts[:int(0.07 * SR)] * np.exp(-np.arange(min(len(ts), int(0.07 * SR))) / SR * 38))
        self.shaker = self.rim = self.conga = self.hat
        self.body = self._world(cut(hum, 0.25, 0.85))

    def _world(self, x):
        f0, t = self.pw.dio(x, SR, f0_floor=70, f0_ceil=330, frame_period=5.0)
        f0 = self.pw.stonemask(x, f0, t, SR)
        return self.pw.cheaptrick(x, f0, t, SR), self.pw.d4c(x, f0, t, SR)

    def _drop(self, x, sec, hi, lo, breath):
        sp, ap = self._world(x)
        n = int(sec / 0.005)
        sp, ap = sp[np.linspace(0, len(sp) - 1, n).astype(int)], ap[np.linspace(0, len(ap) - 1, n).astype(int)]
        k = np.arange(n)
        sp = sp * np.exp(-k / n * 5)[:, None]
        y = self.pw.synthesize(lo + (hi - lo) * np.exp(-k / n * 6), np.ascontiguousarray(sp), np.ascontiguousarray(np.clip(ap + breath, 0, 1)), SR, 5.0)
        y[:60] *= np.linspace(0, 1, 60)
        return _norm(y)

    def hummed(self, midi, sec):
        sp, ap = self.body
        n = max(12, int(sec / 0.005))
        i = np.abs((np.arange(n) + len(sp)) % (2 * len(sp) - 2) - (len(sp) - 1))       # back and forth through the "oo"
        k = np.arange(n)
        f = _hz(midi) * (1 + 0.25 * np.exp(-k / 6.0))
        y = self.pw.synthesize(f, np.ascontiguousarray(sp[i]), np.ascontiguousarray(ap[i] * 0.6), SR, 5.0)
        return _norm(y) * np.minimum(1, np.maximum(0, np.linspace(6, 0, len(y)))) * np.minimum(1, np.arange(len(y)) / 100)


_mouth: Mouth | None = None


def _bass(midi, sec, kind):
    t = _t(max(0.08, sec))
    f = float(_hz(midi))
    rel = np.minimum(1, np.maximum(0, (t[-1] - t) / 0.03))
    if kind == "logdrum":              # amapiano's log drum: a hard, woody hit that drops in pitch and growls
        fr = f * (1 + 0.55 * np.exp(-t * 34))
        ph = 2 * np.pi * np.cumsum(fr) / SR
        return np.tanh(2.6 * (np.sin(ph) + 0.35 * np.sin(2 * ph) * np.exp(-t * 14))) * np.exp(-t * 4.6) * rel
    if kind in ("808", "slide"):
        fr = f * (1 + 0.5 * np.exp(-t * 40)) * (2 ** (np.clip((t - sec * .6) / max(.05, sec * .3), 0, 1) * 5 / 12) if kind == "slide" else 1)
        return np.tanh(1.7 * np.sin(2 * np.pi * np.cumsum(fr * np.ones_like(t)) / SR)) * np.exp(-t * 1.6) * rel
    return (np.sin(2 * np.pi * f * t) + 0.35 * np.sin(4 * np.pi * f * t) + 0.12 * np.sin(6 * np.pi * f * t)) * np.exp(-t * 2.4) * rel


def _keys(notes, sec, kind):
    t = _t(max(0.08, sec))
    out = np.zeros_like(t)
    for m in notes:
        f = float(_hz(m))
        if kind == "pad":
            out += sum(np.sin(2 * np.pi * f * d * t) for d in (0.996, 1, 1.004)) / 3 + 0.25 * np.sin(4 * np.pi * f * t)
        elif kind == "organ":
            out += sum(np.sin(2 * np.pi * f * h * t) * g for h, g in ((1, 1), (2, .55), (3, .3), (4, .2)))
        else:                          # electric piano
            out += np.sin(2 * np.pi * f * t + 1.1 * np.exp(-t * 7) * np.sin(2 * np.pi * f * 2 * t)) * np.exp(-t * 3.0)
    env = np.minimum(1, t / (0.12 if kind == "pad" else 0.006)) * np.minimum(1, (t[-1] - t) / 0.05)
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


def backing(style: str, sections: list[str], key: int, rng, mouth: Mouth | None = None) -> np.ndarray:
    """The music for these bars: sections = "intro" / "verse" / "hook" / "outro" for each bar."""
    s = STYLES[style]
    bars, step = len(sections), 60 / s["bpm"] / 4
    out = np.zeros(int((bars * 16 * step + 1.2) * SR), np.float64)
    drums, tune, air = np.zeros_like(out), np.zeros_like(out), np.zeros_like(out)
    kit, swing = mouth or Kit(rng), s.get("swing", 0) * step
    afro = style in ("afrobeats", "amapiano", "afro-amapiano", "reggae")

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
    for bar, part in enumerate(sections):
        chord = _chord(s["chords"][bar % len(s["chords"])], key)
        hook, quiet = part == "hook", part in ("intro", "outro")
        nxt = sections[bar + 1] if bar + 1 < bars else "outro"
        turn = nxt != part or bar % 4 == 3

        def at(k, loose=0.004, b=bar):                     # a little human looseness
            return (b * 16 + k) * step + (swing if k % 2 else 0) + float(rng.normal(0, loose))
        for k in range(16):
            v = {"x": 1.0, "o": 0.42}
            human = float(rng.uniform(0.86, 1.08))
            gone = nxt == "hook" and part != "hook" and k >= 12        # the drums drop out just before the hook lands
            if not quiet and not gone:
                a, b = kick["hook" if hook else "verse"][k], snare["hook" if hook else "verse"][k]
                if a in v:
                    _add(drums, at(k, 0.001), kit.kick, 0.95 * v[a] * human)
                if b in v:
                    _add(drums, at(k), kit.rim if afro and mouth is None else kit.snare, 0.62 * v[b] * human)
            if s["hat"][k] in v and part != "intro":
                _add(drums, at(k), kit.hat, 0.2 * v[s["hat"][k]] * human * (1 if hook else 0.8))
            if s.get("shaker"):
                _add(drums, at(k), kit.shaker, (0.34 if k % 4 == 2 else 0.15) * human)
            if conga[bar % 2][k] == "x" and part != "intro":
                _add(drums, at(k), kit.conga, 0.34 * human)
        if s.get("roll") and bar % 2 and not quiet:
            for j in range(6):
                _add(drums, at(14, 0) + j * step / 3, kit.hat, 0.09 + 0.025 * j)
        if turn and not quiet and busy and nxt != "hook":
            for j, k in enumerate(sorted(rng.choice([10, 11, 12, 13, 14, 15], 3, replace=False))):
                _add(drums, at(int(k)), kit.conga if afro and mouth is None else kit.snare, 0.28 + 0.1 * j)
        if part == "intro" and nxt != "intro" and busy:
            _add(drums, at(12), kit.snare, 0.35)
            _add(drums, at(14), kit.snare, 0.45)
        low, kind = chord[0] - 12 if chord[0] - 12 >= 30 else chord[0], s["bass"]
        if mouth is not None:
            for k, n, up in ((1, 2, 0), (4, 1.6, 0), (6, 2, 3), (9, 2, 0), (12, 1.6, 7), (14, 1.8, 0)):
                _add(tune, at(k), mouth.hummed(chord[0] + up, n * step), 0.4)
            continue
        if kind == "logdrum":
            hits = [(k, 2.6, lmove[bar % 4][k]) for k in logs[bar % 4]]
        elif kind == "root8":
            hits = [(k, 1.8, 0 if k % 8 else 0) for k in range(0, 16, 2)]
        elif kind == "bounce":
            hits = [(0, 2.6, 0), (3, 2.4, 0), (6, 1.8, 7), (8, 2.6, 0), (11, 2.4, 7 if bar % 2 else -5), (14, 1.8, 0)]
        elif kind == "long":
            hits = [(0, 15, 0)]
        else:
            hits = [(k, 5 if kind in ("808", "slide") else 2.6, 0) for k in range(16) if kick["verse"][k] == "x"]
        if part != "intro":
            for k, n, up in hits:
                _add(tune, at(int(k)), _bass(low + up, n * step, kind), (0.62 if kind == "logdrum" else 0.46) * (1 if not quiet else 0.6))
        hi, kk = [m + 12 for m in chord], s["keys"]
        plan = {"pulse": [(k, 3.6) for k in (0, 4, 8, 12)], "stab": [(k, 2.4) for k in (0, 3, 6, 10)], "offbeat": [(k, 1.7) for k in (2, 6, 10, 14)],
                "skank": [(4, 1.2), (12, 1.2)], "pad": [(0, 16)], "organ": [(0, 7.6), (8, 7.6)]}.get(kk, [(0, 15)])
        for k, n in plan:
            _add(tune, at(k), _keys(hi, n * step, kk if kk != "arp" else "pad"), (0.12 if kk in ("pad", "arp") else 0.13) * (0.6 if s.get("rap") else 1))
        if hook:
            _add(air, at(0), _keys([m + 12 for m in hi[:3]], 16 * step, "pad"), 0.07)
        if not s.get("rap") or hook or part == "intro":
            for j, (k, d, g) in enumerate(lick[bar % 4] if kk != "arp" else [(k, k // 2 % 5, .8) for k in range(0, 16, 2)]):
                m = key + 12 + scale[d % 5] + (12 if hook and j % 3 == 0 else 0)
                near = min((c + 12 * o for c in chord for o in (1, 2)), key=lambda q, m=m: abs(q - m)) if k % 4 == 0 else m
                _add(air, at(k, 0.006), _pluck(near, 3.5 * step, 0.55 if afro else 0.35, bar * 16 + k + 1), 0.24 * g * (1 if hook else 0.7))
    echo = np.zeros_like(air)
    d = int(3 * step * SR)
    echo[d:] = 0.28 * air[:-d]
    pump = np.ones(len(out))                               # the music breathes with the kick
    if mouth is None and busy:
        k = np.abs(_band(np.where(np.abs(drums) > 0.55, 1.0, 0.0), None, 8, 1))
        pump = 1 - 0.35 * np.clip(k / 0.15, 0, 1)
    mix = drums * 0.85 + (tune + air + echo) * pump
    return _limit(_shelf(mix, 6500, 0.6), 0.8)


# ── words -> syllables ──
def syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 1
    n = len(re.findall(r"[aeiouy]+", w))
    if w.endswith("e") and not w.endswith(("le", "ee", "ye")) and n > 1:
        n -= 1
    if re.search(r"[^td]ed$", w) and n > 1:
        n -= 1
    if re.search(r"(ia|io|eo|ua)(?!u)", w) and not re.search(r"(tion|sion|cia|tia)", w):
        n += 1
    return max(1, n)


def _cuts(energy: np.ndarray, a: int, b: int, n: int) -> list[int]:
    """Split frames a..b into n syllables at the quietest points near an even split."""
    edges = [a]
    size = (b - a) / n
    for i in range(1, n):
        mid, r = a + i * size, max(1, int(size * 0.35))
        lo, hi = max(edges[-1] + 2, int(mid - r)), min(b - 2, int(mid + r) + 1)
        edges.append(lo + int(np.argmin(energy[lo:hi])) if hi > lo else max(edges[-1] + 1, int(mid)))
    return edges + [b]


# ── tune and timing ──
def rhythm(count: int, flow: list[int], room: int) -> list[int]:
    """How many 16ths each syllable lasts; fits in `room`, with the last one held."""
    d = [flow[i % len(flow)] for i in range(count)]
    while sum(d) > room and max(d) > 1:
        big = max(d)
        d[len(d) - 1 - d[::-1].index(big)] -= 1
    d[-1] += min(5, max(0, room - sum(d)))
    return d


def tune(count: int, scale: list[int], rng, high: bool, home: bool) -> list[int]:
    """Semitones above the key for each syllable: mostly steps and repeats, now and then a leap, like a sung line."""
    deg, out = int(rng.choice([2, 3, 4] if high else [0, 1, 2])), []
    lo, hi = (1, 7) if high else (-1, 5)
    for _ in range(count):
        out.append(deg)
        deg = int(np.clip(deg + rng.choice([0, 1, -1, 2, -2, 3], p=[.28, .26, .24, .1, .08, .04]), lo, hi))
    if home:
        out[-1] = 5 if high else 0
        if count > 1:
            out[-2] = out[-1] + 1
    return [scale[d % 5] + 12 * (d // 5) for d in out]


class Line:
    """One spoken line: the recording, cut into syllables."""

    def __init__(self, audio: np.ndarray, words: list[tuple[float, float, str]]):
        import parselmouth
        a0 = max(0.0, words[0][0] - 0.01) if words else 0.0
        end = min(len(audio) / SR, words[-1][1] + 0.06) if words else len(audio) / SR
        self.x = np.ascontiguousarray(audio[int(a0 * SR):int(end * SR)], np.float64)
        pitch = parselmouth.Sound(self.x, SR).to_pitch(time_step=HOP, pitch_floor=70, pitch_ceiling=320).selected_array["frequency"]
        self.f0 = pitch
        self.middle = float(np.median(pitch[pitch > 0])) if (pitch > 0).any() else 120.0
        n = int(SR * HOP)
        low = _band(self.x, 200, 3000)
        e = np.log(np.add.reduceat(low ** 2, np.arange(0, len(low), n)) + 1e-9)
        e = np.convolve(e, np.ones(5) / 5, "same")
        cuts, last = [], len(e) - 1
        for k, (a, b, w) in enumerate(words):
            a = int((a - a0) / HOP)
            b = int((words[k + 1][0] - a0) / HOP) if k + 1 < len(words) and words[k + 1][0] - b < 0.12 else int((b - a0) / HOP)
            a, b = max(0, min(last - 2, a)), min(last, b)
            if b - a >= 3:
                c = _cuts(e, a, b, min(syllables(w), max(1, (b - a) // 8)))
                cuts += list(zip(c, c[1:]))
        self.parts: list[tuple[int, int]] = cuts


def voice(line: Line, notes: list[int] | None, starts: list[float], lengths: list[float], key: int, total: float, beat: float = 0.0) -> np.ndarray:
    """The line sung (notes = semitones above the key) or rapped (notes = None). The recording itself is moved in time and
    pitch, syllable by syllable; no syllable is stretched so far that it starts to buzz."""
    import parselmouth
    from parselmouth.praat import call
    most, cells, out_t = (2.3 if notes is not None else 1.15), [], 0.0
    pieces, marks, pos = [], [], 0.0          # source sound with rests put in; (source from, to, speed); pitch marks
    pitch_marks: list[tuple[float, float]] = []
    prev = float(key + notes[0]) if notes else 0.0
    for i, (a, b) in enumerate(line.parts):
        if i >= len(starts):
            break
        seg = line.x[int(a * HOP * SR):int(b * HOP * SR)]
        size = len(seg) / SR
        if size < 0.02:
            continue
        rest = starts[i] - out_t
        if rest > 0.012:
            pieces.append(np.zeros(int(rest * SR)))
            pos += len(pieces[-1]) / SR
            out_t += rest
        room = max(0.06, (starts[i + 1] if i + 1 < len(starts) else starts[i] + lengths[i]) - out_t)
        want = min(room, lengths[i], size * most)
        want = max(want, size * 0.45)
        head, tail = min(0.07, size * 0.35), min(0.05, size * 0.25)
        if want > size:                       # only the vowel is held; consonants keep their speed
            hold = size - head - tail
            sp = (want - head - tail) / hold
            marks += [(pos, pos + head, 1.0), (pos + head, pos + size - tail, sp), (pos + size - tail, pos + size, 1.0)]
        else:
            sp = want / size
            head = tail = 0.0
            marks.append((pos, pos + size, sp))
        if notes is not None:
            note = float(key + notes[i])
            for s in np.linspace(0, 1, max(4, int(want / 0.012))):
                o = s * want                  # seconds into the sung syllable -> place in the recording
                src = (o if o <= head else head + (o - head) / sp if want > size and o < want - tail else size - (want - o) if want > size
                       else o / sp)
                glide = prev + (note - prev) * min(1.0, o / 0.07) if abs(prev - note) < 8 else note
                wob = 0.22 * np.sin(2 * np.pi * 5.2 * o) * np.clip((o - 0.25) / 0.2, 0, 1)
                drift = 0.06 * np.sin(1.7 * (out_t + o)) + 0.05 * np.sin(4.1 * (out_t + o) + 1)      # nobody holds a note perfectly
                pitch_marks.append((pos + min(size - 1e-4, max(0.0, src)), float(_hz(glide + wob + drift))))
            prev = note
        g = seg.copy()
        if beat and notes is None:
            g *= 1.18 if abs(starts[i] / beat - round(starts[i] / beat)) < 0.05 else 0.92
        if want < room - 0.03 or i + 1 == len(line.parts):          # it ends before the next one: let it die away softly
            k = min(len(g), int(0.045 * SR))
            g[-k:] *= np.linspace(1, 0, k) ** 0.7
        pieces.append(g)
        pos += size
        out_t += want
        cells.append(i)
    if not cells:
        return np.zeros(int(total * SR))
    x = np.concatenate(pieces + [np.zeros(int(0.05 * SR))])
    snd = parselmouth.Sound(x, SR)
    m = call(snd, "To Manipulation", 0.01, 65, 350)
    dur = call("Create DurationTier", "d", 0, snd.duration)
    at = 0.0
    for a, b, sp in marks:
        if a > at + 0.002:                    # a rest, as long as it is
            call(dur, "Add point", at + 0.0002, 1.0)
            call(dur, "Add point", a - 0.0002, 1.0)
        call(dur, "Add point", a + 0.0002, float(sp))
        call(dur, "Add point", b - 0.0002, float(sp))
        at = b
    call([dur, m], "Replace duration tier")
    if notes is not None:
        tier = call("Create PitchTier", "p", 0, snd.duration)
        seen = -1.0
        for s, hz in pitch_marks:
            if s > seen + 0.0005:
                call(tier, "Add point", s, hz)
                seen = s
        call([tier, m], "Replace pitch tier")
    y = call(m, "Get resynthesis (overlap-add)").values[0]
    out = np.zeros(int(total * SR))
    out[:min(len(out), len(y))] = y[:len(out)]
    return out


def _shelf(x, freq, gain):
    """Turn everything above `freq` down (gain < 1) or up, gently."""
    low = _band(x, None, freq, 1)
    return low + (x - low) * gain


def _polish(v: np.ndarray, sung: bool) -> np.ndarray:
    """A warm, close voice: even loudness, the harsh region (2.5-5 kHz) and sharp S sounds held back, a small room."""
    v = _band(v, 75)
    lev = np.sqrt(np.maximum(_band(v * v, None, 6, 1), 1e-9))
    v = v * (0.12 / np.maximum(lev, 0.03)) ** 0.35
    harsh = _band(v, 2600, 5200)
    v = v - (0.35 if sung else 0.2) * harsh
    ess = _band(v, 5200, 10500)
    el = np.sqrt(np.maximum(_band(ess * ess, None, 30, 1), 0))
    v = v - ess * np.clip(1 - 0.03 / np.maximum(el, 1e-6), 0, 0.6)
    v = _norm(v + 0.18 * _band(v, 120, 320))
    n = int(SR * (1.1 if sung else 0.3))
    room = np.random.default_rng(5).standard_normal(n) * np.exp(-np.arange(n) / SR * (4.5 if sung else 16))
    wet = _norm(fftconvolve(v, _band(room, 250, 3500))[:len(v)])
    return _norm(v) + (0.10 if sung else 0.03) * wet


def _sections(lyrics: str) -> list[tuple[str, str]]:
    """[(verse|hook, line)]; [Hook], (Chorus): etc. are directions, not words to sing."""
    out, part = [], "verse"
    for ln in re.split(r"\n+|(?<=\S)\s+/\s+", lyrics):
        ln = re.sub(r"[*_#>`\"]", "", ln).strip()
        tag = re.fullmatch(r"[\[(]?\s*(intro|verse|hook|chorus|bridge|outro|pre-?chorus|refrain)\b[^\])]*[\])]?:?", ln, re.I)
        if tag:
            part = "hook" if tag[1].lower() in ("hook", "chorus", "refrain") else "verse"
        elif re.search(r"\w", ln):
            out.append((part, re.sub(r"\[[^\]]*\]", "", ln).strip()))
    return out[:24]


def render(lyrics: str, style: str, speak, delivery: str = "auto", beatbox: bool = False, speak_all=None) -> tuple[np.ndarray, dict]:
    """The finished song (mono float, SR) and what's in it. `speak(text)` -> (audio at SR, [(start, end, word)]);
    `speak_all(lines)` -> {line: the same} says them all in one go (whatever it couldn't is spoken line by line)."""
    style = style_name(style)
    s = STYLES[style]
    step = 60 / s["bpm"] / 4
    lines = _sections(lyrics)
    rng = np.random.default_rng(zlib.crc32(f"{style}|{lyrics}".encode()))
    key = 43 + int(rng.integers(-2, 3))
    global _mouth
    if beatbox and _mouth is None:
        _mouth = Mouth(speak)                              # cut once, then kept
    mouth = _mouth if beatbox else None
    if not lines:                                          # only a beat
        music = backing(style, ["intro"] * 1 + ["verse"] * 4 + ["hook"] * 4 + ["verse"] * 2 + ["hook"] * 4 + ["outro"], key, rng, mouth)
        return _norm(music, 0.9), {"style": style, "bpm": s["bpm"], "lines": 0, "notes": []}
    once = list(dict.fromkeys(ln for _, ln in lines))       # a hook that comes back is spoken once
    spoken = dict(speak_all(once)) if speak_all else {}
    rest = [ln for ln in once if ln not in spoken]
    with ThreadPoolExecutor(3) as pool:                    # (more at a time and the voice service starts refusing)
        spoken.update(zip(rest, pool.map(speak, rest)))
    with ThreadPoolExecutor(2) as pool:
        taken = dict(zip(once, pool.map(lambda ln: Line(*spoken[ln]), once)))
    parts = [taken[ln] for _, ln in lines]
    # sing where this voice lives: the middle of the tune sits just above its speaking pitch
    natural = 69 + 12 * np.log2(float(np.median([p.middle for p in parts])) / 440)
    key = int(round(natural)) - 3 + int(rng.integers(-1, 2))
    intro = 2
    at_bar, plan, sheet = intro, [], []
    verse_tune = {p: tune(48, s["scale"], rng, p == "hook", False) for p in ("verse", "hook")}
    answer = {p: tune(48, s["scale"], rng, p == "hook", False) for p in ("verse", "hook")}
    for i, ((part, words), ln) in enumerate(zip(lines, parts)):
        count = len(ln.parts)
        if not count:
            continue
        rap = delivery == "rap" or (delivery == "auto" and s.get("rap") and part != "hook")
        bars = 2 if s["bpm"] > 95 else 1
        while count * (1 if rap or step > 0.13 else 1.35) > bars * 16 - 2:
            bars += 1
        durs = rhythm(count, s["flow"], bars * 16 - 2)
        t0 = at_bar * 16 * step
        starts = np.concatenate([[0], np.cumsum(durs)[:-1]]) * step + rng.normal(0, 0.006, count).clip(-0.012, 0.012)
        starts[0] = max(0.0, starts[0])
        starts = np.maximum.accumulate(starts)
        notes = None
        if not rap:                                        # call, call, answer, home: a tune you can follow
            line_no = sum(1 for p, *_ in plan if p == part)
            notes = list((answer if line_no % 4 == 2 else verse_tune)[part][:count])
            if line_no % 2:
                scale = s["scale"]
                notes[-1] = 12 if part == "hook" else 0
                if count > 1:
                    notes[-2] = scale[1] + (12 if part == "hook" else 0)
        lengths = [d * step * (0.96 if not rap else 0.94) for d in durs]
        if rap:                                            # talked, not held: no syllable drags
            lengths = [min(x, max(0.17, 1.25 * (b - a) * HOP)) for x, (a, b) in zip(lengths, ln.parts)]
        plan.append((part, t0, voice(ln, notes, list(starts), lengths, key, bars * 16 * step + 0.4, 4 * step), notes, ln, list(starts), lengths, bars))
        for j in range(count):
            sheet.append((t0 + starts[j], lengths[j], None if notes is None else key + notes[j]))
        at_bar += bars
    total_bars = at_bar + 1
    sections = ["intro"] * intro + [p[0] for p in plan for _ in range(p[7])] + ["outro"]
    music = backing(style, sections[:total_bars], key, rng, mouth)
    vox = np.zeros(len(music) + SR)
    for part, t0, v, notes, ln, starts, lengths, bars in plan:
        _add(vox, t0, v)
        if part == "hook" and notes is not None:           # a second voice a third or so above, quietly
            scale = s["scale"]
            up = [next(x for x in sorted(q + 12 * o for q in scale for o in range(-1, 4)) if x > m + 2) for m in notes]
            _add(vox, t0 + 0.014, _shelf(voice(ln, up, starts, lengths, key, bars * 16 * step + 0.4), 3000, 0.6), 0.22)
    dry = vox[:len(music)]
    vox = _polish(dry, any(p[3] is not None for p in plan))[:len(music)]
    loud = np.sqrt(np.maximum(_band(vox * vox, None, 5, 1), 0))
    duck = 1 - 0.38 * np.clip(loud / 0.12, 0, 1)            # the music makes room for the words
    mix = _limit(vox + _norm(music) * 0.5 * duck)
    fade = int(SR * 1.0)
    mix[-fade:] *= np.linspace(1, 0, fade)
    return _norm(mix, 0.93), {"style": style, "bpm": s["bpm"], "lines": len(plan), "notes": sheet, "dry": dry, "key": key}
