"""The singing itself: turns a spoken line into a sung (or rapped) one without rebuilding the voice.

The recording is cut into single cycles of the voice and laid out again (pitch-synchronous overlap-add), so breath, colour and
mouth stay real. A line is ONE unbroken path through the recording: consonants run at speaking speed and arrive before the beat,
the vowel lands on it, and long notes wander about inside the steady part of the vowel instead of being stretched. The tune
follows what is measured in trained singers (Saitou, Goto, Unoki, Akagi 2007): the pitch overshoots and settles, dips into
consonants, drifts a little, and long notes get a vibrato that starts late and is never quite regular.

If the singing vocoder `data/models/singing/*.onnx` (PC-NSF-HiFiGAN, not downloaded by itself) is there, it renders the same path.
"""
from __future__ import annotations

import logging
import re
import threading

import numpy as np
from scipy.signal import butter, lfilter, resample_poly, sosfilt, sosfiltfilt

log = logging.getLogger("junior.singer")
SR = 24000
HOP = 120                    # 5 ms
FINE = 8                     # the recording is kept 8 times finer, so a cycle can start between two samples (else the pitch rasps)


def hz(midi):
    return 440.0 * 2 ** ((np.asarray(midi, float) - 69) / 12)


def midi(f):
    return 69 + 12 * np.log2(np.maximum(np.asarray(f, float), 1e-6) / 440)


def band(x, lo=None, hi=None, order=2, still=False):
    """Keep lo..hi Hz (`still`: without moving anything in time)."""
    if lo and hi:
        sos = butter(order, [lo, min(hi, SR * .49)], "band", fs=SR, output="sos")
    else:
        sos = butter(order, lo or hi, "high" if lo else "low", fs=SR, output="sos")
    return sosfiltfilt(sos, x) if still and len(x) > 60 else sosfilt(sos, x)


def smooth(x, n):
    n = max(1, int(n)) | 1
    return np.convolve(np.pad(x, n // 2, mode="edge"), np.ones(n) / n, "valid") if n > 1 and len(x) else np.asarray(x, float)


def smooth_rows(x, n):
    return np.stack([smooth(c, n) for c in x.T], 1)


# ── words: how many syllables, and which one is stressed ──
WEAK = set("a an the and or but of to in on at for from with by as is are was were be been am i you he she it we they me him her us them my "
           "your his its our their that this than then so if when while till until i'm you're we're it's i'll we'll can could will would "
           "should have has had do does did not into over like just".split())


def syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 1
    known = {"every": 2, "everything": 3, "evening": 2, "being": 2, "fire": 1, "higher": 2, "going": 2, "area": 3, "idea": 3, "junior": 2, "people": 2,
             "somewhere": 2, "something": 2, "sometimes": 2, "someone": 2, "business": 2, "lovely": 2, "quiet": 2, "science": 2, "create": 2, "poem": 2}
    if w in known:
        return known[w]
    n = len(re.findall(r"[aeiouy]+", w))
    if w.endswith("e") and not re.search(r"([^aeiou]le|ee|ye|ie|oe|ue)$", w) and n > 1:
        n -= 1
    if re.search(r"[^td]ed$", w) and n > 1:
        n -= 1
    if re.search(r"[^aeiou](some|more|side|where|times?)[a-z]", w) and n > 2:
        n -= 1
    if re.search(r"(ia|io|eo|ua)(?!u)", w) and not re.search(r"(tion|sion|cia|tia|geon|gion)", w):
        n += 1
    if re.search(r"[aeiou]ing$", w):
        n += 1
    return max(1, n)


def stresses(word: str) -> list[float]:
    """0..1 for each syllable: little words are light, and most English words lean on one syllable."""
    w, n = re.sub(r"[^a-z']", "", word.lower()), syllables(word)
    if n == 1:
        return [0.25 if w in WEAK else 0.9]
    strong = 0
    if re.search(r"(tion|sion|cian|ic|ity|ical|ious|ial)s?$", w):
        strong = max(0, n - (3 if re.search(r"(ity|ical)$", w) else 2))
    elif re.match(r"(a[bcdfgklmnprstw]|be|re|de|un|for(?=g|e)|to(?=day|night|morrow|gether)|with|in(?=s|v|t)|dis|mis|ex|en|com|con|per|pre|pro(?=v|t|m)|sur|hel(?=lo))", w) \
            and w not in ("any", "anywhere", "after", "always", "angel", "answer", "apple", "action", "and", "better", "being", "ready", "really", "record", "never", "inside",
                          "under", "comma", "common", "person", "perfect", "promise", "even", "every", "everything", "ever", "enter", "energy", "devil", "bedroom", "river"):
        strong = 1
    out = [0.35 if abs(i - strong) % 2 == 1 or i != strong else 1.0 for i in range(n)]
    return [0.3 + 0.35 * v if w in WEAK else v for v in out]


class Syl:
    """One syllable in the recording (all in samples): a..z, where the vowel starts (v), its steady part (s0..s1)."""
    __slots__ = ("a", "v", "s0", "s1", "z", "stress", "word", "first", "last", "loud")

    def __init__(self, a, v, s0, s1, z, stress, word, first, last, loud):
        self.a, self.v, self.s0, self.s1, self.z, self.stress, self.word, self.first, self.last, self.loud = a, v, s0, s1, z, stress, word, first, last, loud


class Take:
    """One spoken line, listened to closely: every cycle of the voice, every syllable and the steady part of its vowel."""

    def __init__(self, audio: np.ndarray, words: list[tuple[float, float, str]]):
        import parselmouth
        from parselmouth.praat import call
        a0 = max(0.0, words[0][0] - 0.08)
        end = min(len(audio) / SR, words[-1][1] + 0.12)
        x = np.asarray(audio[int(a0 * SR):int(end * SR)], np.float64)
        k = min(len(x) // 4, int(0.012 * SR))
        x = x.copy()
        x[:k] *= np.linspace(0, 1, k)
        x[-k:] *= np.linspace(1, 0, k)
        self.x = band(x, 60, None, still=True)
        self.fine = resample_poly(np.pad(self.x, 2 * HOP), FINE, 1)
        snd = parselmouth.Sound(self.x, SR)
        pp = call(snd, "To PointProcess (periodic, cc)", 68, 400)
        marks = np.array([call(pp, "Get time from index", i + 1) for i in range(int(call(pp, "Get number of points")))]) * SR
        self.marks = marks if len(marks) > 4 else np.arange(100, len(x) - 100, 200.0)
        gap = np.diff(self.marks)
        self.per = np.concatenate([gap, gap[-1:]])                          # the length of each cycle ...
        lone = self.per > SR / 62
        self.per[lone] = np.concatenate([[200.0], self.per[:-1]])[lone]     # ... or of the one before it at the end of a voiced stretch
        self.per = np.clip(self.per, SR / 420, SR / 62)
        n = len(self.x) // HOP + 1
        self.n = n
        voiced, f = np.zeros(n, bool), np.zeros(n)
        for i, m in enumerate(self.marks):
            lo, hi = int(m / HOP), int((m + self.per[i]) / HOP) + 1
            voiced[lo:hi], f[lo:hi] = True, SR / self.per[i]
        self.voiced = voiced
        self.f = f
        self.middle = float(np.median(SR / self.per))
        self.level = np.sqrt(smooth(self.x ** 2, 2 * HOP)[::HOP][:n] + 1e-10)
        self.level = np.pad(self.level, (0, n - len(self.level)), mode="edge")
        st = np.where(voiced, midi(np.maximum(f, 40)), np.nan)              # small dips of the pitch on consonants, kept for the tune
        good = np.flatnonzero(voiced)
        filled = np.interp(np.arange(n), good, st[good]) if len(good) else np.zeros(n)
        self.tune = smooth(filled, 5)
        self.micro = np.clip(smooth(filled, 3) - smooth(filled, 37), -1.6, 0.6)
        self._cut([(a - a0, b - a0, w) for a, b, w in words])

    def _cut(self, words):
        n = self.n
        core = np.sqrt(smooth(band(self.x, 320, 2900, still=True) ** 2, 3 * HOP)[::HOP][:n] + 1e-10)
        core = 20 * np.log10(np.pad(core, (0, n - len(core)), mode="edge")) - np.where(self.voiced, 0, 14)
        son = smooth(core, 3)
        frames = np.lib.stride_tricks.sliding_window_view(np.pad(self.x, 256), 512)[::HOP][:n]
        spec = np.abs(np.fft.rfft(frames * np.hanning(512))) ** 2
        fr = np.fft.rfftfreq(512, 1 / SR)
        cents = np.geomspace(250, 5000, 17)
        shape = np.stack([10 * np.log10(spec[:, (fr >= c / 1.15) & (fr <= c * 1.15)].mean(1) + 1e-9) for c in cents], 1)
        shape -= shape.mean(1, keepdims=True)
        self.moving = np.concatenate([[0], np.abs(np.diff(smooth_rows(shape, 5), axis=0)).mean(1)])          # how fast the sound changes (dB a step)
        self.syls: list[Syl] = []
        for wi, (a, b, w) in enumerate(words):
            a, b = int(a * SR / HOP), int(b * SR / HOP)
            if wi + 1 < len(words) and words[wi + 1][0] * SR / HOP - b < 24:
                b = int(words[wi + 1][0] * SR / HOP)                        # no hole between words said in one breath
            a, b = max(0, min(n - 4, a)), min(n - 1, max(a + 4, b))
            want = max(1, min(syllables(w), (b - a) // 9))
            if self.syls and a < self.syls[-1].z // HOP:
                a = self.syls[-1].z // HOP
            tops = self._tops(son[a:b], want)
            edges = [a] + [a + p + int(np.argmin(son[a + p:a + q + 1])) for p, q in zip(tops, tops[1:])] + [b]
            strong = stresses(w)
            for i, t in enumerate(tops):
                lo, hi, t = edges[i], max(edges[i + 1], edges[i] + 3), a + t
                top = son[t]
                v = t
                while v > lo and son[v - 1] > top - 9 and self.voiced[v - 1]:
                    v -= 1
                rise = np.diff(son[max(lo, v - 6):t + 1])                   # where the mouth opens: the steepest rise near there
                if len(rise) > 2 and rise.max() > 1.0:
                    v = max(lo, v - 6) + int(np.argmax(rise)) + 1
                e = t
                while e < hi - 1 and son[e + 1] > top - 8 and self.voiced[e + 1]:
                    e += 1
                e = max(e, v + 3)
                s0, s1 = self._steady(shape, son, v, e)
                s = strong[i] if i < len(strong) else 0.4
                self.syls.append(Syl(lo * HOP, v * HOP, s0 * HOP, s1 * HOP, hi * HOP, s, wi, i == 0, i == len(tops) - 1, float(self.level[s0:s1 + 1].mean())))

    @staticmethod
    def _tops(e, want):
        """The `want` loudest open-mouth moments, a syllable's length apart."""
        n = len(e)
        peaks = [i for i in range(n) if e[i] == e[max(0, i - 5):i + 6].max()] or [n // 2]
        picked = []
        for i in sorted(peaks, key=lambda i: -e[i] - (0 if 1 < i < n - 2 else -4)):
            if all(abs(i - p) >= 12 and min(e[min(i, p):max(i, p) + 1]) < min(e[i], e[p]) - 0.7 for p in picked):
                picked.append(i)
            if len(picked) == want:
                break
        while len(picked) < want:                                          # two vowels running into each other: share the room evenly
            ends = sorted([0] + picked + [n - 1])
            g = int(np.argmax(np.diff(ends)))
            picked.append((ends[g] + ends[g + 1]) // 2)
            picked = sorted(set(picked))
            if len(picked) >= n // 2:
                break
        return sorted(picked)[:want]

    @staticmethod
    def _steady(shape, son, v, e):
        """The stretch of the vowel that changes least: where a note can be held. Early in the vowel, so 'I' holds 'ah', not 'ee'."""
        size = int(np.clip((e - v) * 0.55, 4, 40))
        last = max(v + 1, int(v + (e - v) * 0.72) - size)
        best, at = None, v + 1
        for i in range(v + 1 if e - v < 12 else v + 4, max(last, v + 2) + 1):
            j = min(i + size, len(shape) - 1)
            if j - i < 2:
                break
            cost = float(np.abs(np.diff(shape[i:j:2], axis=0)).mean()) + .25 * float(shape[i:j].std(0).mean()) - 0.10 * float(son[i:j].mean()) + 0.6 * (i - v) / max(1, e - v)
            if best is None or cost < best:
                best, at = cost, i
        return at, min(at + size, len(shape) - 2)


class Note:
    """What one syllable has to do: when its vowel lands, how long it lasts (seconds), and the note (None = as spoken)."""
    __slots__ = ("at", "long", "midi", "accent", "rest", "runs")

    def __init__(self, at, long, midi=None, accent=0.0, rest=False, runs=()):
        self.at, self.long, self.midi, self.accent, self.rest, self.runs = at, long, midi, accent, rest, runs


def _path(take: Take, notes: list[Note], rng, sung: bool):
    """Where in the recording the voice is at each 5 ms of the result (sample, moving normally?), one phrase after another.
    Returns the first moment (seconds, before the first beat) and the pieces [(seconds, sample at start, sample at end, held?)]."""
    syls = take.syls[:len(notes)]
    pieces, clock = [], None
    lead0 = min(0.32, (syls[0].v - max(0, syls[0].a - 240)) / SR)
    start = clock = notes[0].at - lead0
    pieces.append((lead0, syls[0].v - lead0 * SR, syls[0].v, False))
    clock = notes[0].at
    for i, (s, nt) in enumerate(zip(syls, notes)):
        nxt = syls[i + 1] if i + 1 < len(syls) else None
        stop = nxt is None or nt.rest
        if stop:                                                           # the end of a phrase: hold, close the word, let go
            to, room = s.z + (0 if nxt is not None else int(.05 * SR)), nt.long
        else:
            to, room = nxt.v, notes[i + 1].at - nt.at
        to = max(to, s.s1 + HOP)
        have = (to - s.v) / SR
        if room >= have:                                                   # hold the vowel
            pieces += [((s.s0 - s.v) / SR, s.v, s.s0, False)] if s.s0 > s.v else []
            pieces += [(room - have + (s.s1 - s.s0) / SR, s.s0, s.s1, True), ((to - s.s1) / SR, s.s1, to, False)]
        else:                                                              # too short: a quicker vowel first, consonants hardly
            vowel, rest = (s.s1 - s.v) / SR, (to - s.s1) / SR
            fast = max(vowel * .42, room - rest)
            rest_t = room - fast if room - fast > .3 * rest else .3 * rest
            fast = max(.02, room - rest_t)
            pieces += [(fast, s.v, s.s1, False), (rest_t, s.s1, to, False)]
        clock = nt.at + room
        if stop and nxt is not None:                                       # a rest, then the next word starts on its own
            lead = min(0.30, (nxt.v - nxt.a) / SR + .01)
            gap = notes[i + 1].at - lead - clock
            if gap < 0.02:
                lead = max(.03, notes[i + 1].at - clock)
                gap = 0.0
            if gap > 0:
                pieces.append((gap, -1, -1, False))
            pieces.append((lead, nxt.v - lead * SR, nxt.v, False))
    return start, pieces


def _walk(take, pieces, rng):
    """The path as one array (a step each millisecond): sample in the recording, -1 where the voice rests; and how held it is."""
    src, held = [], []
    clock, made = 0.0, 0
    for sec, a, b, hold in pieces:
        clock += sec
        n = int(round(clock * 1000)) - made
        made += max(0, n)
        if n <= 0:
            continue
        if a < 0:
            src.append(np.full(n, -1.0))
            held.append(np.zeros(n))
            continue
        if not hold or n / 1000 * SR <= (b - a) * 1.15:
            src.append(np.linspace(a, b, n, endpoint=False))
            held.append(np.zeros(n))
            continue
        # a slow drift through the steady part, and round it a quick wander back and forth over a few cycles (fewer where the sound is moving)
        tail = min(n // 3, int((b - a) * .4 / SR * 1000))                  # the last stretch runs at the natural speed into what follows
        turn = b - tail * SR / 1000
        drift = np.linspace(a, turn, n - tail)
        rate = take.moving[int(a / HOP):int(b / HOP) + 1].mean() / 5 + 1e-3     # dB a millisecond
        wide = float(np.clip(.85 / rate, 7, 24)) * SR / 1000
        out, off, way, goal, speed = np.empty(n), 0.0, 1, wide * .8, .9
        lo, hi = max(a - .3 * (b - a), 0), b
        for i in range(n - tail):
            out[i] = min(hi, max(lo, drift[i] + off))
            off += way * speed * SR / 1000
            if off * way >= goal:
                way, speed, goal = -way, rng.uniform(.75, 1.05), wide * rng.uniform(.55, 1)
        k = min(n - tail, 25)
        out[n - tail - k:n - tail] = np.linspace(out[n - tail - k], turn, k)
        out[n - tail:] = np.linspace(turn, b, tail, endpoint=False)
        src.append(out)
        held.append(np.minimum(1, np.minimum(np.arange(n), np.arange(n)[::-1]) / 30))
    return np.concatenate(src), np.concatenate(held)


def _slow_noise(n, cut, rng, rate=1000):
    """Slow wandering, spread 1."""
    k = max(4, int(n / rate * cut * 2) + 3)
    y = np.interp(np.linspace(0, k - 1, n), np.arange(k), rng.standard_normal(k))
    y = smooth(y, rate / cut / 3)
    return y / max(1e-6, float(y.std())) if n > 50 else y * 0


STYLE = dict(settle=0.030, damp=0.62, vib=0.34, vib_after=0.30, rate=5.5, scoop=0.45, fall=1.2, drift=0.09)


def tune_curve(notes: list[Note], start: float, n: int, micro: np.ndarray, rng, how: dict) -> np.ndarray:
    """The pitch at each millisecond (midi), as a person sings it, not as it's written."""
    t = start + np.arange(n) / 1000
    aim = np.full(n, float(notes[0].midi))
    fresh = True
    spans = []
    for i, nt in enumerate(notes):
        end = notes[i + 1].at if i + 1 < len(notes) and not nt.rest else nt.at + nt.long
        steps = [(nt.at - 0.045, nt.midi)] + [(nt.at + at, m) for at, m in nt.runs]        # the new note is reached for before its vowel
        for at, m in steps:
            aim[t >= at] = m
        if fresh or (nt.long > 0.4 and rng.random() < how["scoop"]):        # leaning into the note from below
            deep = rng.uniform(.8, 1.9) if fresh else rng.uniform(.5, 1.3)
            aim[(t >= nt.at - 0.3 if fresh else t >= nt.at - 0.045) & (t < nt.at + rng.uniform(.0, .05))] = nt.midi - deep
        spans.append((nt.at + (nt.runs[-1][0] if nt.runs else 0), end, nt))
        fresh = nt.rest
        if nt.rest or i + 1 == len(notes):                                  # letting go: the voice sinks a little as it stops
            aim[t >= end - 0.07] = (nt.runs[-1][1] if nt.runs else nt.midi) - how["fall"] * rng.uniform(.4, 1.2)
    # overshoot and settle: a lightly damped spring (one step per ms)
    w, z = how["settle"], how["damp"]
    b = [w * w]
    a = [1 + 2 * z * w + w * w, -2 - 2 * z * w, 1.0]
    base = aim[0]
    y = lfilter(b, a, aim - base) + base
    vib, swell = np.zeros(n), np.zeros(n)
    for a0, e0, nt in spans:
        if e0 - a0 < how["vib_after"] + 0.22 or how["vib"] <= 0:
            continue
        i0, i1 = int((a0 + how["vib_after"] * rng.uniform(.8, 1.25) - start) * 1000), min(n, int((e0 - start) * 1000))
        m = i1 - i0
        if m < 150:
            continue
        rate = how["rate"] * rng.uniform(.93, 1.07) * (1 + 0.07 * _slow_noise(m, 2.0, rng)) * np.linspace(.96, 1.05, m)
        size = how["vib"] * rng.uniform(.75, 1.2) * np.minimum(1, np.arange(m) / 420) ** 1.2 * (1 + 0.22 * _slow_noise(m, 2.5, rng))
        size *= np.minimum(1, np.arange(m)[::-1] / 90)
        ph = 2 * np.pi * np.cumsum(rate) / 1000
        vib[i0:i1] += size * (np.sin(ph) + 0.12 * np.sin(2 * ph + 1))
        swell[i0:i1] += size * np.sin(ph + 0.5)
    y = y + vib + how["drift"] * _slow_noise(n, 1.3, rng) + 0.045 * _slow_noise(n, 7, rng) + 0.65 * micro
    return y, swell


def sing(take: Take, notes: list[Note], rng, how: dict | None = None, size: float = 1.0) -> tuple[float, np.ndarray]:
    """The line performed: (when its sound starts in seconds, the sound). `size` < 1 is a slightly bigger throat (for a double)."""
    how = {**STYLE, **(how or {})}
    notes = notes[:len(take.syls)]
    if not notes:
        return 0.0, np.zeros(1)
    sung = notes[0].midi is not None
    start, pieces = _path(take, notes, rng, sung)
    src, held = _walk(take, pieces, rng)
    n = len(src)
    at = np.clip((src / HOP).astype(int), 0, take.n - 1)
    live = src >= 0
    t = start + np.arange(n) / 1000
    if sung:
        pitch, swell = tune_curve(notes, start, n, np.where(live, take.micro[at], 0) * (1 - held), rng, how)
    else:                                                                  # rap: the tune of speech, with more life on the strong words
        mid = float(midi(take.middle))
        pitch, swell = mid + 0.4 + 1.12 * (np.where(live, take.tune[at], mid) - mid), np.zeros(n)
        for nt in notes:
            pitch += nt.accent * 1.5 * np.exp(-0.5 * ((t - nt.at - 0.06) / 0.075) ** 2)
        pitch = smooth(pitch, 9) + 0.05 * _slow_noise(n, 5, rng)
    # loudness: words even out as they do when sung, strong ones lean forward, the phrase swells and lets go
    loud = np.ones(n)
    usual = float(np.median([s.loud for s in take.syls]))
    for i, (s, nt) in enumerate(zip(take.syls, notes)):
        a = int((nt.at - .05 - start) * 1000)
        b = int(((notes[i + 1].at - .05 if i + 1 < len(notes) else nt.at + nt.long + .3) - start) * 1000)
        loud[max(0, a):max(0, b)] = np.clip((usual / max(s.loud, usual * .2)) ** (.7 if sung else .45), .5, 2.2) * (1 + (.16 if sung else .3) * nt.accent)
    loud = smooth(loud, 61)
    if sung:
        whole = np.arange(n) / max(1, n)
        loud *= .86 + .2 * np.sin(np.pi * np.clip(whole * .9 + .08, 0, 1)) + 0.10 * swell
        loud *= 1 + 0.05 * _slow_noise(n, 3, rng)
    even = np.ones(n)
    if held.any():                                                          # wandering in the vowel must not flutter in loudness
        lv = take.level[at]
        goal = lv.copy()
        i = 0
        while i < n:
            if held[i] > 0:
                j = i
                while j < n and held[j] > 0:
                    j += 1
                goal[i:j] = np.linspace(lv[i:min(j, i + 60)].mean(), lv[max(i, j - 60):j].mean() * .92, j - i)
                i = j
            i += 1
        even = np.clip(goal / np.maximum(lv, 1e-5), .5, 2) ** held
    amp = loud * even
    for i in np.flatnonzero(np.diff(live.astype(int))):                     # soft edges round every rest: nothing is chopped
        if live[i]:
            k = min(70, i)
            amp[i - k:i + 1] *= np.cos(np.linspace(0, np.pi / 2, k + 1))
        else:
            amp[i + 1:i + 9] *= np.linspace(.1, 1, len(amp[i + 1:i + 9]))
    k = min(90 if sung else 40, n)
    amp[-k:] *= np.cos(np.linspace(0, np.pi / 2, k)) ** 1.3
    out = neural(take, src, pitch, amp) if vocoder() and sung else None
    return start, out if out is not None else _lay(take, src, live, pitch, amp, rng, size)


def _lay(take: Take, src, live, pitch, amp, rng, size) -> np.ndarray:
    """Lay the cycles of the recording along the path, one every 1/pitch seconds (hiss and breath: straight through)."""
    n, total = len(src), int(len(src) * SR / 1000)
    out, weight = np.zeros(total + 1200), np.zeros(total + 1200)
    marks, per, fine, pad = take.marks, take.per, take.fine, 2 * HOP
    f = hz(pitch)
    pos, last, step = 0.0, -1, 1
    flutter = 0.0
    while pos < total - 1:
        ms = min(n - 1, int(pos * 1000 / SR))
        if not live[ms]:
            pos += 48
            last = -1
            continue
        s = src[ms] + (pos * 1000 / SR - ms) * (src[min(n - 1, ms + 1)] - src[ms] if abs(src[min(n - 1, ms + 1)] - src[ms]) < 200 else 0)
        k = int(np.searchsorted(marks, s))
        if k >= len(marks) or (k and s - marks[k - 1] < marks[k] - s):
            k -= 1
        if abs(marks[k] - s) <= per[k] * 0.75 and take.voiced[min(take.n - 1, int(s / HOP))]:
            if k == last:                                                   # the very same cycle twice in a row is what buzzes
                j = k + step
                if not (0 <= j < len(marks)) or abs(marks[j] - s) > 2.6 * per[k]:
                    step, j = -step, k - step
                if 0 <= j < len(marks) and abs(marks[j] - s) <= 2.6 * per[k]:
                    k = j
            else:
                step = 1 if k > last else -1
            last = k
            flutter = 0.6 * flutter + rng.normal(0, 0.0022)                 # no throat is a clock
            hop = SR / f[ms] * (1 + flutter)
            c, half = marks[k], float(per[k])
            half = min(max(half, hop * .8), 1.25 * half)
        else:
            c, half, hop, last = s, 120.0, 120.0, -1
        i0 = int(np.ceil(pos - half))
        m = np.arange(i0, int(pos + half) + 1)
        r = m - pos
        w = 0.5 + 0.5 * np.cos(np.pi * r / half)
        at = ((c + r * size + pad) * FINE + 0.5).astype(int)
        ok = (at >= 0) & (at < len(fine)) & (m >= 0)
        g = np.where(ok, fine[np.clip(at, 0, len(fine) - 1)], 0.0) * w
        m, w = m[ok], w[ok]
        out[m] += g[ok] * amp[ms]
        weight[m] += w
        pos += hop
    return (out / np.maximum(weight, 0.6))[:total]


def breath(sec: float, rng, size: float = 1.0) -> np.ndarray:
    """Air drawn in before a phrase: noise shaped by an open mouth, swelling and stopping short of the word."""
    n = int(sec * SR)
    x = rng.standard_normal(n)
    y = band(x, 350, 1100) * .55 + band(x, 1300, 2300) * .8 + band(x, 2900, 4200) * .55 + band(x, 5000, 8000) * .28
    u = np.linspace(0, 1, n)
    env = np.minimum(1, u / .55) ** 1.6 * np.minimum(1, (1 - u) / .16)
    return y / 2.2 * env * (1 + .15 * _slow_noise(n, 9, rng, SR)) * size


# ── the singing vocoder, if the user ever agrees to download it ──
_voc: list = []
_voc_lock = threading.Lock()


def vocoder():
    """The ONNX session (PC-NSF-HiFiGAN, 44.1 kHz, 128 mel bands, hop 512), or None. Looked for once."""
    with _voc_lock:
        if not _voc:
            _voc.append(None)
            from ..config import DATA
            found = sorted((DATA / "models" / "singing").glob("*.onnx")) if (DATA / "models" / "singing").is_dir() else []
            if found:
                try:
                    import onnxruntime as ort
                    o = ort.SessionOptions()
                    o.intra_op_num_threads, o.inter_op_num_threads = 2, 1
                    s = ort.InferenceSession(str(found[0]), o, providers=["CPUExecutionProvider"])
                    if {"mel", "f0"} <= {i.name for i in s.get_inputs()}:
                        _voc[0] = s
                    log.info("singing vocoder %s: %s", found[0].name, "ready" if _voc[0] else "not one I can use")
                except Exception as e:
                    log.info("singing vocoder didn't load: %s", e)
        return _voc[0]


def _mel(x44: np.ndarray) -> np.ndarray:
    """The picture of the sound that vocoder reads: log mel, 40-16000 Hz (Slaney scale), window 2048, hop 512."""
    pad = (2048 - 512) // 2
    fr = np.lib.stride_tricks.sliding_window_view(np.pad(x44, pad, mode="reflect"), 2048)[::512]
    mag = np.abs(np.fft.rfft(fr * np.hanning(2049)[:-1], axis=1))
    def to(f): return np.where(f < 1000, f * 3 / 200, 15 + np.log(np.maximum(f, 1) / 1000) * 27 / np.log(6.4))
    def back(m): return np.where(m < 15, m * 200 / 3, 1000 * np.exp((m - 15) * np.log(6.4) / 27))
    edges = back(np.linspace(to(np.array(40.0)), to(np.array(16000.0)), 130))
    f = np.fft.rfftfreq(2048, 1 / 44100)
    up = (f[None] - edges[:-2, None]) / np.diff(edges)[:-1, None]
    down = (edges[2:, None] - f[None]) / np.diff(edges)[1:, None]
    bank = np.maximum(0, np.minimum(up, down)) * (2 / (edges[2:] - edges[:-2]))[:, None]
    return np.log(np.maximum(mag @ bank.T, 1e-5)).astype(np.float32)


def neural(take: Take, src, pitch, amp) -> np.ndarray | None:
    """The same path and tune, drawn as a mel picture and sung by the vocoder. None = it failed (the cycles are laid instead)."""
    try:
        if not hasattr(take, "mel"):
            take.mel = _mel(resample_poly(take.x, 147, 80))
        frames = int(len(src) / 1000 * 44100 / 512)
        ms = np.minimum(len(src) - 1, (np.arange(frames) + .5) * 512 / 44.1).astype(int)
        where = np.clip(src[ms] * 44100 / SR / 512 - .5, 0, len(take.mel) - 1.001)
        i, w = where.astype(int), (where % 1)[:, None]
        mel = take.mel[i] * (1 - w) + take.mel[np.minimum(i + 1, len(take.mel) - 1)] * w + np.log(np.maximum(amp[ms], 1e-4))[:, None]
        mel = np.where((src[ms] < 0)[:, None], np.log(1e-5), mel)
        f0 = hz(pitch[ms])
        y = np.ravel(vocoder().run(None, {"mel": mel[None].astype(np.float32), "f0": f0[None].astype(np.float32)})[0])
        y = resample_poly(y.astype(np.float64), 80, 147)
        want = int(len(src) * SR / 1000)
        return np.pad(y, (0, max(0, want - len(y))))[:want]
    except Exception as e:
        log.info("singing vocoder failed: %s", e)
        _voc[0] = None
        return None
