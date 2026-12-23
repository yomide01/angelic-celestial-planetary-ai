"""Junior's singing voice: real notes, real rhythm, over a beat in the style asked for. Also rap and beatboxing.

How it works: the usual voice speaks each line; every word is cut into syllables; the WORLD vocoder (pyworld, offline)
gives each syllable its own note and length, with glides and vibrato, in time with the beat. Rap keeps the natural voice
tune but locks every syllable to the beat. The beats, chords and bass are made here with numpy; the beatbox is made from
mouth-like sounds. Nothing is downloaded and nothing is copied from existing songs.
"""
from __future__ import annotations

import logging
import re
import zlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np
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


def backing(style: str, bars: int, key: int, rng, mouth: Mouth | None = None, intro: int = 0) -> np.ndarray:
    s = STYLES[style]
    step = 60 / s["bpm"] / 4
    out = np.zeros(int((bars * 16 * step + 1.2) * SR), np.float64)
    drums, tune = np.zeros_like(out), np.zeros_like(out)
    kit, swing, beatbox = mouth or Kit(rng), s.get("swing", 0) * step, mouth is not None
    logs = ([3, 6, 10, 11, 14], [2, 3, 6, 8, 11, 14, 15])
    for bar in range(bars):
        chord = _chord(s["chords"][bar % len(s["chords"])], key)
        at = lambda k, b=bar: (b * 16 + k) * step + (swing if k % 2 else 0)          # noqa: E731
        fill = bar % 4 == 3
        for k in range(16):
            v = {"x": 1.0, "o": 0.45}
            if s["kick"][k] in v:
                _add(drums, at(k), kit.kick, 0.95 * v[s["kick"][k]])
            if s["snare"][k] in v:
                _add(drums, at(k), kit.rim if style.startswith("afro") and not beatbox else kit.snare, (0.85 if style.startswith("afro") else 0.65) * v[s["snare"][k]])
            if s["hat"][k] in v and bar >= intro // 2:
                _add(drums, at(k), kit.hat, 0.26 * v[s["hat"][k]])
            if s.get("shaker"):
                _add(drums, at(k), kit.hat if beatbox else kit.shaker, (0.4 if k % 4 == 2 else 0.2))
            if s.get("conga", "." * 16)[k] == "x":
                _add(drums, at(k), kit.conga, 0.42)
        if s.get("roll") and bar % 2:
            for j in range(6):
                _add(drums, at(14) + j * step / 3, kit.hat, 0.12 + 0.03 * j)
        if fill and s["snare"].strip("."):
            for j, k in enumerate((13, 14, 15)):
                _add(drums, at(k), kit.snare, 0.25 + 0.1 * j)
        if s["hat"].strip("."):
            _add(drums, at(14 if bar % 2 else 6), kit.open, 0.16)
        low, kind = chord[0] - 12 if chord[0] - 12 >= 30 else chord[0], s["bass"]
        if beatbox:
            for k, n, up in ((1, 2, 0), (4, 1.6, 0), (6, 2, 3), (9, 2, 0), (12, 1.6, 7), (14, 1.8, 0)):
                _add(tune, at(k), mouth.hummed(chord[0] + up, n * step), 0.4)
            continue
        elif kind == "logdrum":
            hits = [(k, 2.6) for k in logs[bar % 2]]
        elif kind == "root8":
            hits = [(k, 1.8) for k in range(0, 16, 2)]
        elif kind == "bounce":
            hits = [(0, 2.6), (3, 2.4), (6, 1.8), (8, 2.6), (11, 2.4), (14, 1.8)]
        elif kind == "long":
            hits = [(0, 15)]
        else:
            hits = [(k, 5 if kind in ("808", "slide") else 2.6) for k in range(16) if s["kick"][k] == "x"]
        for i, (k, n) in enumerate(hits):
            up = 7 if kind in ("bounce", "logdrum") and i % 3 == 2 else 0
            _add(tune, at(k), _bass(low + up, n * step, kind), 0.8 if kind == "logdrum" else 0.5)
        hi = [m + 12 for m in chord]
        kk = s["keys"]
        plan = {"pulse": [(k, 3.6) for k in (0, 4, 8, 12)], "stab": [(k, 2.4) for k in (0, 3, 6, 10)], "offbeat": [(k, 1.7) for k in (2, 6, 10, 14)],
                "skank": [(4, 1.2), (12, 1.2)], "pad": [(0, 16)], "organ": [(0, 7.6), (8, 7.6)]}.get(kk)
        if plan:
            for k, n in plan:
                _add(tune, at(k), _keys(hi, n * step, kk), (0.2 if kk != "pad" else 0.15) * (0.45 if s.get("rap") else 1))
        else:                          # arpeggio
            seq = [hi[0], hi[1], hi[2], hi[1] + 12, hi[2], hi[1], hi[2], hi[1]]
            for i, m in enumerate(seq):
                _add(tune, at(i * 2), _keys([m], 5 * step, "ep"), 0.26)
    return np.tanh(out + drums * 0.9 + tune)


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
    """One spoken line, taken apart by WORLD."""

    def __init__(self, audio: np.ndarray, words: list[tuple[float, float, str]]):
        import pyworld as pw
        x = np.ascontiguousarray(audio[:int((words[-1][1] + 0.15) * SR)] if words else audio, np.float64)
        f0, t = pw.dio(x, SR, f0_floor=70, f0_ceil=330, frame_period=HOP * 1000)
        self.f0 = pw.stonemask(x, f0, t, SR)
        self.sp = pw.cheaptrick(x, self.f0, t, SR)
        self.ap = pw.d4c(x, self.f0, t, SR)
        freq = np.linspace(0, SR / 2, self.sp.shape[1])
        e = np.log(self.sp[:, (freq > 200) & (freq < 3000)].sum(1) + 1e-12)
        e = np.convolve(e, np.ones(5) / 5, "same")
        self.parts: list[tuple[int, int]] = []
        last = len(self.f0) - 1
        for i, (a, b, w) in enumerate(words):
            a, b = min(last - 2, int(a / HOP)), min(last, int(b / HOP))
            if b - a >= 3:
                c = _cuts(e, a, b, min(syllables(w), max(1, (b - a) // 8)))
                self.parts += list(zip(c, c[1:]))


def _stretch(a: int, b: int, n: int) -> np.ndarray:
    """Which source frame to use for each of n output frames: consonants keep their speed, the vowel is held."""
    size = b - a
    if n <= size:
        return np.linspace(a, b - 1, n)
    head, tail = min(16, int(size * 0.4)), min(12, int(size * 0.3))
    hold = n - head - tail
    return np.concatenate([np.arange(a, a + head), np.linspace(a + head, b - tail - 1, hold), np.arange(b - tail, b)])


def voice(line: Line, notes: list[int] | None, starts: list[float], lengths: list[float], key: int, total: float, beat: float = 0.0) -> np.ndarray:
    """The line sung (notes = semitones above the key) or rapped (notes = None), syllable by syllable."""
    import pyworld as pw
    n = int(total / HOP) + 1
    src, f0, gain = np.zeros(n), np.zeros(n), np.zeros(n)
    said = line.f0[line.f0 > 0]
    middle = float(np.median(said)) if len(said) else 140.0
    target = np.zeros(n)
    prev_end = 0
    for i, (a, b) in enumerate(line.parts):
        s = max(prev_end, int((starts[i] - 0.03) / HOP))
        m = min(n - s, max(6, int(lengths[i] / HOP)))
        if m < 6:
            break
        idx = _stretch(a, b, m)
        src[s:s + m] = idx
        near = np.clip(np.round(idx).astype(int), 0, len(line.f0) - 1)
        voiced = line.f0[near] > 0
        if notes is None:                       # rap: your own tune of speech, flatter and tighter
            f0[s:s + m] = np.where(voiced, middle * (np.maximum(line.f0[near], 1) / middle) ** 1.25 * 1.06, 0)
        else:
            f0[s:s + m] = voiced
            target[s:s + m] = key + notes[i]
        env = np.ones(m)
        k = min(4, m // 3)
        env[:k] = np.linspace(0.3, 1, k)
        k = min(10 if notes is not None else 5, m // 3)
        env[-k:] = np.linspace(1, 0.35 if i + 1 < len(line.parts) else 0, k)
        if notes is None and beat:              # rap: lean on the syllables that land on a beat
            env = env * (1.25 if abs(starts[i] / beat - round(starts[i] / beat)) < 0.05 else 0.85)
        gain[s:s + m] = env
        prev_end = s + m
    if notes is not None:
        on = target > 0
        if not on.any():
            return np.zeros(int(total * SR))
        pos = np.flatnonzero(on)
        curve = np.interp(np.arange(n), pos, target[pos])
        w = np.hanning(15)                      # about 70 ms to slide from note to note
        curve = np.convolve(np.pad(curve, 7, "edge"), w / w.sum(), "valid")
        change = np.flatnonzero(np.diff(target, prepend=-1) != 0)
        held = np.arange(n) - change[np.searchsorted(change, np.arange(n), "right") - 1]
        depth = np.clip((held * HOP - 0.22) / 0.25, 0, 1) * 0.28
        curve = curve + depth * np.sin(2 * np.pi * 5.4 * np.arange(n) * HOP)
        f0 = np.where(f0 > 0, _hz(curve), 0)
    lo = np.clip(src.astype(int), 0, len(line.f0) - 2)
    fr = (src - lo)[:, None]
    sp = line.sp[lo] ** (1 - fr) * line.sp[lo + 1] ** fr
    ap = np.clip(line.ap[lo] * (1 - fr) + line.ap[lo + 1] * fr, 0, 1)
    sp = sp * (gain[:, None] ** 2) + 1e-16
    y = pw.synthesize(np.ascontiguousarray(f0, np.float64), np.ascontiguousarray(sp), np.ascontiguousarray(ap), SR, HOP * 1000)
    return y[:int(total * SR)]


def _polish(v: np.ndarray, sung: bool) -> np.ndarray:
    v = _band(v, 90)
    lev = np.sqrt(np.maximum(_band(v * v, None, 9, 1), 1e-9))
    v = v * (0.12 / np.maximum(lev, 0.02)) ** 0.55                      # even out loud and quiet words
    v = _norm(v) + 0.35 * _band(_norm(v), 2500, 9000)
    n = int(SR * (0.9 if sung else 0.35))
    room = np.random.default_rng(5).standard_normal(n) * np.exp(-np.arange(n) / SR * (5.5 if sung else 14))
    wet = _norm(fftconvolve(v, _band(room, 300, 6000))[:len(v)])
    return _norm(v) + (0.11 if sung else 0.04) * wet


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


def render(lyrics: str, style: str, speak, delivery: str = "auto", beatbox: bool = False) -> tuple[np.ndarray, dict]:
    """The finished song (mono float, SR) and what's in it. `speak(text)` -> (audio at SR, [(start, end, word)])."""
    style = style_name(style)
    s = STYLES[style]
    step = 60 / s["bpm"] / 4
    lines = _sections(lyrics)
    rng = np.random.default_rng(zlib.crc32(f"{style}|{lyrics}".encode()))
    key = 45 + int(rng.integers(-2, 3))                    # A2 or so: comfortable for a man's voice
    global _mouth
    if beatbox and _mouth is None:
        _mouth = Mouth(speak)                              # cut once, then kept
    mouth = _mouth if beatbox else None
    if not lines:                                          # only a beat
        music = backing(style, 8, key, rng, mouth)
        return _norm(music, 0.9), {"style": style, "bpm": s["bpm"], "lines": 0, "notes": []}
    once = list(dict.fromkeys(ln for _, ln in lines))       # a hook that comes back is spoken once
    with ThreadPoolExecutor(8) as pool:
        spoken = dict(zip(once, pool.map(speak, once)))
    with ThreadPoolExecutor(2) as pool:
        taken = dict(zip(once, pool.map(lambda ln: Line(*spoken[ln]), once)))
    parts = [taken[ln] for _, ln in lines]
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
        starts = np.concatenate([[0], np.cumsum(durs)[:-1]]) * step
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
    music = backing(style, total_bars, key, rng, mouth, intro)
    vox = np.zeros(len(music) + SR)
    for part, t0, v, notes, ln, starts, lengths, bars in plan:
        _add(vox, t0, v)
        if part == "hook" and notes is not None:           # a second voice a third or so above, quietly
            scale = s["scale"]
            up = [next(x for x in sorted(q + 12 * o for q in scale for o in range(-1, 4)) if x > m + 2) for m in notes]
            _add(vox, t0 + 0.012, voice(ln, up, starts, lengths, key, bars * 16 * step + 0.4), 0.32)
    dry = vox[:len(music)]
    vox = _polish(dry, any(p[3] is not None for p in plan))[:len(music)]
    loud = np.sqrt(np.maximum(_band(vox * vox, None, 5, 1), 0))
    duck = 1 - 0.38 * np.clip(loud / 0.12, 0, 1)            # the music makes room for the words
    mix = np.tanh(vox * 1.05 + _norm(music) * 0.42 * duck)
    fade = int(SR * 1.0)
    mix[-fade:] *= np.linspace(1, 0, fade)
    return _norm(mix, 0.93), {"style": style, "bpm": s["bpm"], "lines": len(plan), "notes": sheet, "dry": dry, "key": key}
