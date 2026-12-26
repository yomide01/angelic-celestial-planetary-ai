"""Angelic's own voice, taken out of what the microphone hears, so that he can hear you while he talks.

He knows exactly what he is playing. `Player` plays it (and can go quiet, hold and carry on within a tenth of a second) and
leaves a copy in `Reference`; `Echo` learns how the speakers and the room change that sound on its way to the microphone and
subtracts it. What is left is you, or nothing. Only numpy: about 5% of one core while he talks, nothing at all otherwise.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque

import numpy as np

log = logging.getLogger("angelic.echo")
SR = 16000
FRAME = 1280                    # 80 ms, as the microphone delivers it
BANDS = 20
OVER = 2.0                      # how far above what may be left of him a band must rise to count as you
HOP = 320                       # the filter works in steps of 20 ms...
PARTS = 12                      # ...and covers 240 ms of room
MARGIN = 48                     # the filter begins 3 ms before the loudest path, in case the delay was measured a little late


def to16k(pcm: np.ndarray, sr: int) -> np.ndarray:
    """Any sound as the ears have it: one channel, 16 kHz, -1..1."""
    x = np.asarray(pcm)
    if x.ndim > 1:
        x = x.mean(axis=1)
    x = x.astype(np.float32) / (32768.0 if np.asarray(pcm).dtype == np.int16 else 1.0)
    if sr == SR or not len(x):
        return x
    g = int(np.gcd(sr, SR))
    n = -(-len(x) // (sr // g)) * (sr // g)            # whole numbers of samples on both sides
    out = n * SR // sr
    spec = np.fft.rfft(x, n)
    keep = np.zeros(out // 2 + 1, spec.dtype)
    m = min(len(keep), len(spec))
    keep[:m] = spec[:m]
    return (np.fft.irfft(keep, out) * (out / n)).astype(np.float32)[:-(-len(x) * SR // sr)]


class Reference:
    """The last 20 seconds of what came out of the speakers, by the clock (time.perf_counter, in samples of 16 kHz)."""

    def __init__(self, seconds: int = 20):
        self.size = seconds * SR
        self.x = np.zeros(self.size, np.float32)
        self.end: int | None = None                 # the sample after the last one written
        self.begun = self.begun_at = 0              # goes up with every new sound: its delay is measured again

    def begin(self, when: float):
        """A new sound starts, at that moment by the clock."""
        start = int(when * SR)
        if self.end is None or start > self.end + self.size or start < self.end - self.size:
            self.x[:] = 0
        elif start > self.end:
            self._put(np.zeros(start - self.end, np.float32), self.end)
        self.end = self.begun_at = start
        self.begun += 1

    def write(self, x: np.ndarray):
        if self.end is None or not len(x):
            return
        self._put(x, self.end)
        self.end += len(x)

    def _put(self, x: np.ndarray, at: int):
        x = x[-self.size:]
        i = at % self.size
        n = min(len(x), self.size - i)
        self.x[i:i + n] = x[:n]
        self.x[:len(x) - n] = x[n:]

    def read(self, start: int, n: int) -> np.ndarray:
        out = np.zeros(n, np.float32)
        if self.end is None:
            return out
        a, b = max(start, self.end - self.size), min(start + n, self.end)
        if b > a:
            i = a % self.size
            k = min(b - a, self.size - i)
            out[a - start:a - start + k] = self.x[i:i + k]
            out[a - start + k:b - start] = self.x[:b - a - k]
        return out


class Feed:
    """Sound that is still arriving (live mode's own voice): add() as it comes, end() after the last of it."""
    def __init__(self, sr: int = 24000):
        self.sr, self.ended = sr, False
        self.x, self.near = np.zeros((0, 1), np.float32), np.zeros(0, np.float32)
        self.words = ""                             # what is being said, as far as it is known
        self._rest = np.zeros(0, np.int16)

    def add(self, pcm: np.ndarray):
        pcm = np.concatenate([self._rest, pcm])
        n = len(pcm) // 480 * 480                   # whole steps for the ears' 16 kHz as well
        pcm, self._rest = pcm[:n], pcm[n:]
        if n:
            self.near = np.concatenate([self.near, to16k(pcm, self.sr)])        # (the ears' part first: the player looks at x)
            self.x = np.concatenate([self.x, (pcm.astype(np.float32) / 32768)[:, None]])

    def end(self):
        self.ended = True

    @property
    def seconds(self) -> float:
        return len(self.x) / self.sr


class Player:
    """Plays a ready sound. duck(True): clearly quieter at once, the words run on; pause(): silent, and resume() goes on from there."""
    LOW = 0.4
    RAMP = 0.03                                     # seconds from loud to quiet: quicker clicks

    def __init__(self, reference: Reference | None = None, latency: float | str = 0.12):
        self.reference = reference or Reference()
        self.latency = latency
        self.gain, self.held = 1.0, False           # what is wanted
        self.playing = False
        self.held_at = 0.0

    def duck(self, on: bool):
        self.gain = self.LOW if on else 1.0

    def pause(self):
        self.held, self.held_at = True, time.perf_counter()

    def resume(self):
        self.held, self.gain = False, 1.0

    def source(self, pcm: np.ndarray, sr: int):
        """fill(out) puts the next samples into `out` and returns False after the last one (apart from play, so tests need no sound card)."""
        feed = pcm if isinstance(pcm, Feed) else None
        if feed is None:
            x = np.asarray(pcm)
            x = x.astype(np.float32) / (32768.0 if x.dtype == np.int16 else 1.0)
            x = x.reshape(len(x), -1)
            near = to16k(pcm, sr)
        else:
            x, near = feed.x, feed.near
        step = 1.0 / max(1, int(self.RAMP * sr))
        st = {"at": 0, "level": 0.0 if self.held else self.gain, "out": 0, "ref": 0}

        def fill(out: np.ndarray) -> bool:
            nonlocal x, near
            last = feed is None or feed.ended
            if feed is not None:
                x = feed.x
                near = feed.near
            n, at = len(out), st["at"]
            want = 0.0 if self.held else self.gain
            was = st["level"]
            if was == want == 0.0:
                g, k = np.zeros(n, np.float32), 0                                  # held: the place is kept
            else:
                way = np.sign(want - was) * step * np.arange(1, n + 1, dtype=np.float32)
                g = np.clip(was + way, min(was, want), max(was, want)) if was != want else np.full(n, was, np.float32)
                k = min(n, len(x) - at)
                if want == 0.0:                                                     # held in the middle: from where it fell silent
                    k = min(k, int(np.count_nonzero(g)))
            out[:] = 0
            out[:k] = x[at:at + k] * g[:k, None]
            st["level"] = float(g[-1]) if n else was
            st["out"] += n
            m = st["out"] * SR // sr - st["ref"]                                   # the same moment, for the ears
            st["ref"] += m
            heard = np.zeros(m, np.float32)
            if k:
                a, kk = at * SR // sr, min(m, k * SR // sr)
                part = near[a:a + kk]
                heard[:len(part)] = part * np.interp(np.arange(len(part)) * (sr / SR), np.arange(k), g[:k]) if was != want else part * was
            self.reference.write(heard)
            st["at"] = at + k
            return st["at"] < len(x) or not last
        fill.state = st
        return fill

    def play_feed(self, feed: Feed, stop: threading.Event, on_level=lambda v: None):
        """As play(), for sound that is still coming in: starts at once and waits, silent, when the next piece is late."""
        import sounddevice as sd
        fill, done, first, late = self.source(feed, feed.sr), threading.Event(), [True], time.time()

        def cb(out, n, t, status):
            if first[0]:
                first[0] = False
                ahead = t.outputBufferDacTime - t.currentTime
                self.reference.begin(time.perf_counter() + (ahead if 0 < ahead < 1 else 0.1))
            if stop.is_set():
                out[:] = 0
                raise sd.CallbackAbort
            if not fill(out):
                raise sd.CallbackStop
        self.playing = True
        hop = feed.sr // 20
        try:
            with sd.OutputStream(samplerate=feed.sr, channels=1, dtype="float32", latency=self.latency, callback=cb, finished_callback=done.set) as out:
                while not stop.is_set() and not done.is_set():
                    at = fill.state["at"]
                    part = feed.x[at:at + hop]
                    on_level(0.0 if self.held or not len(part) else float(np.clip(np.sqrt(np.sqrt(np.mean(part ** 2)) / 0.2), 0, 1)) * (0.3 if self.gain < 1 else 1.0))
                    late = time.time() if len(part) or self.held else late
                    if time.time() - late > 6:                  # the line broke in the middle of it
                        break
                    if self.held and time.perf_counter() - self.held_at > 6:
                        self.resume()
                    done.wait(0.05)
                if stop.is_set():
                    out.abort()
        finally:
            self.playing = False

    def play(self, pcm: np.ndarray, sr: int, stop: threading.Event, on_level=lambda v: None):
        """Blocking, until its end or `stop`. The loudness goes to on_level about 20 times a second."""
        import sounddevice as sd
        if not len(pcm):
            return
        fill, done, first = self.source(pcm, sr), threading.Event(), [True]
        hop = int(sr * 0.05)
        f = np.asarray(pcm, np.float32).reshape(len(pcm), -1)[:, 0] / (32768.0 if np.asarray(pcm).dtype == np.int16 else 1.0)
        env = np.array([np.sqrt(np.mean(f[i:i + hop] ** 2)) for i in range(0, len(f), hop)] or [0.0])
        env = np.clip(np.sqrt(env / max(float(np.percentile(env, 95)), 1e-4)) * 0.95, 0, 1)

        def cb(out, n, t, status):
            if first[0]:
                first[0] = False
                ahead = t.outputBufferDacTime - t.currentTime
                self.reference.begin(time.perf_counter() + (ahead if 0 < ahead < 1 else 0.1))
            if stop.is_set():
                out[:] = 0
                raise sd.CallbackAbort              # not a word more: what waits in the sound card is dropped
            if not fill(out):
                raise sd.CallbackStop
        self.playing = True
        channels = 1 if np.asarray(pcm).ndim == 1 else np.asarray(pcm).shape[1]
        try:
            with sd.OutputStream(samplerate=sr, channels=channels, dtype="float32", latency=self.latency, callback=cb, finished_callback=done.set) as out:
                while not stop.is_set() and not done.is_set():
                    i = fill.state["at"] // hop
                    on_level(0.0 if self.held else float(env[min(i, len(env) - 1)]) * (0.3 if self.gain < 1 else 1.0))
                    if self.held and time.perf_counter() - self.held_at > 6:
                        self.resume()               # nobody came back to it: an answer never stays stuck
                    done.wait(0.05)
                if stop.is_set():
                    out.abort()
        finally:
            self.playing = False


class Echo:
    """clean(frame, when) gives the frame without Angelic's own voice (for the voiceprint and the words); `sharp` is the same with the
    last of him pressed down too (to tell whether anybody else speaks: it is hard on your voice as well). A frequency-domain Kalman
    filter: it doesn't unlearn the room while you both talk, which a plain adaptive filter does."""
    KEEP = 0.9998                                   # how slowly a learned room is given up

    def __init__(self, reference: Reference):
        self.ref = reference
        self.W = np.zeros((PARTS, HOP + 1), np.complex64)
        self.P = np.full((PARTS, HOP + 1), 0.1, np.float32)
        self.X = np.zeros((PARTS, HOP + 1), np.complex64)
        self.N = np.full(HOP + 1, 1e-2, np.float32)
        self.count = 0                              # microphone samples so far
        self.leads: deque = deque(maxlen=40)        # the clock against that count: the smallest is the truth, the rest came late
        self.base: int | None = None
        self.shift: int | None = None               # how long his sound takes to the microphone, in samples (with the sound card's own delay)
        self.begun = -1
        self.mic = np.zeros(SR * 2, np.float32)
        self.learned = 0                            # frames with his voice in them that the filter has worked on
        self.own = 0.0                              # how loud his voice in the microphone is right now (as subtracted), with its fading
        self.left = 0.0                             # how loud the rest is
        self.active = False                         # is he playing something?
        self.found = False                          # ...and is it known where it lies in the microphone's sound?
        self.since = 0
        self.window = np.sqrt(np.hanning(2 * HOP + 1)[:-1]).astype(np.float32)
        hz = np.fft.rfftfreq(2 * HOP, 1 / SR)
        edges = np.concatenate([[0], np.geomspace(200, 8000, BANDS)])
        self.band = np.clip(np.searchsorted(edges, hz, side="right") - 1, 0, BANDS - 1)
        self.wide = np.bincount(self.band, minlength=BANDS)
        self.was = np.zeros((2, HOP), np.float32)   # the last step of what was left and of what was taken away
        self.over = np.zeros(HOP, np.float32)
        self.trail = np.zeros(BANDS, np.float32)    # his voice dies away in the room
        self.sharp = np.zeros(FRAME, np.float32)
        self.mean = np.zeros((2, BANDS), np.float32)
        self.cov = np.full((2, BANDS), 1e-9, np.float32)
        self.cov[0] *= 0.3
        self.leak = np.full(BANDS, 0.3, np.float32)  # how much of what was taken away is still there, band by band (a speaker bends sound: that part stays)

    def _polish(self, out: np.ndarray, gone: np.ndarray) -> np.ndarray:
        """What the filter can't take away (distortion, a room that has just changed) moves with his voice: turned down in the bands
        where it is no more than that. Comes 20 ms late."""
        res = np.empty_like(out)
        for i in range(0, len(out), HOP):
            e, y = out[i:i + HOP], gone[i:i + HOP]
            E = np.fft.rfft(np.concatenate([self.was[0], e]) * self.window)
            Y = np.fft.rfft(np.concatenate([self.was[1], y]) * self.window)
            self.was[0], self.was[1] = e, y
            pe = np.bincount(self.band, E.real ** 2 + E.imag ** 2, BANDS) / self.wide
            py = np.bincount(self.band, Y.real ** 2 + Y.imag ** 2, BANDS) / self.wide
            self.trail = np.maximum(py, 0.7 * self.trail)
            if py.sum() > 1e-6:                     # how the two rise and fall together: your voice doesn't follow his, so it hardly counts
                self.mean[0] += 0.02 * (pe - self.mean[0])
                self.mean[1] += 0.02 * (py - self.mean[1])
                dy = py - self.mean[1]
                self.cov[0] = 0.98 * self.cov[0] + 0.02 * (pe - self.mean[0]) * dy
                self.cov[1] = 0.98 * self.cov[1] + 0.02 * dy * dy
                self.leak = np.clip(self.cov[0] / (self.cov[1] + 1e-9), 0.003, 1.0)
            g = np.sqrt(np.clip(1 - OVER * self.leak * self.trail / (pe + 1e-9), 0.003, 1.0))
            s = np.fft.irfft(E * g[self.band]).astype(np.float32) * self.window
            res[i:i + HOP] = self.over + s[:HOP]
            self.over = s[HOP:]
        return res

    def lost(self):
        """Frames were dropped: the count no longer fits the clock."""
        self.leads.clear()
        self.base = self.shift = None
        self.since = 0

    @property
    def ready(self) -> bool:
        """Can what is left be trusted to be somebody else? Yes when he is silent, or once the room is learned."""
        return not self.active or self.found and self.learned >= 10

    def played(self, n: int) -> np.ndarray | None:
        """What he said in the last n samples of microphone sound; None = not known."""
        if self.base is None or self.shift is None:
            return None
        return self.ref.read(self.base + self.count - self.shift - n, n)

    def _delay(self, at: int) -> int | None:
        """Where his voice lies in the last 1.6 s of microphone sound at most (GCC-PHAT); None = not sure."""
        n = min(int(SR * 1.6), self.since * FRAME)  # (only this sound: the one before lay a little differently)
        m = self.mic[-n:]
        early = SR // 5                             # the clocks may disagree by this much either way
        r = self.ref.read(at - n - SR // 2, n + SR // 2 + early)
        if float(np.sqrt(np.mean(r ** 2))) < 0.003 or float(np.sqrt(np.mean(m ** 2))) < 0.0005:
            return None
        size = 1 << 16
        c = np.fft.rfft(m, size) * np.conj(np.fft.rfft(r, size))
        hz = np.fft.rfftfreq(size, 1 / SR)
        c[(hz < 200) | (hz > 5000)] = 0
        c /= np.abs(c) + 1e-3 * float(np.abs(c).max())
        x = np.fft.irfft(c, size)
        lags = np.arange(-early, SR // 2)           # delay of the microphone behind the reference
        v = x[(lags - SR // 2) % size]
        k = int(np.argmax(np.abs(v)))
        rest = np.abs(np.concatenate([v[:max(0, k - 40)], v[k + 40:]]))
        return int(lags[k]) if abs(v[k]) > 2.2 * float(np.percentile(rest, 99.5)) else None

    def clean(self, frame: np.ndarray, when: float) -> np.ndarray:
        """frame: 80 ms, int16; when: the clock at its end. Returns float32, -1..1."""
        d = frame.astype(np.float32) / 32768.0
        self.count += len(d)
        self.leads.append(int(when * SR) - self.count)
        self.mic = np.concatenate([self.mic[len(d):], d])
        if self.begun != self.ref.begun and (self.shift is None or self.base is None or self.base + self.count - self.shift >= self.ref.begun_at):
            # a new sound has reached the microphone (until then it was the end of the last one): the clocks are laid side by side again
            self.begun, self.base, self.since, self.shift = self.ref.begun, min(self.leads), 0, None
        if self.base is None:
            self.base = min(self.leads)
        at = self.base + self.count                 # the end of this frame, by the clock
        self.active = float(np.abs(self.ref.read(at - SR // 2, SR // 2 + FRAME)).max()) > 0.002
        self.left, self.found, self.sharp = float(np.sqrt(np.mean(d ** 2))), self.shift is not None, d
        if not self.active:
            self.own = 0.0
            return d
        self.since += 1
        if self.since >= 4 and self.since % (2 if self.shift is None else 12) == 0:
            got = self._delay(at)
            if got is not None and (self.shift is None or abs(got - self.shift) > 40):
                self.shift, self.found = got, True
                self.P = np.maximum(self.P, 0.1 if not self.learned else 0.01)
                n = min(len(self.mic), self.since * FRAME)             # what was heard of him so far teaches it at once
                self.X[:] = 0
                self._take(self.mic[-n:-len(d)], at - len(d))
        if self.shift is None:
            self.own = 0.0                          # not found yet (or there are headphones): nothing to take away
            return d
        out = self._take(d, at)
        taken = float(np.sqrt(np.mean((d - out) ** 2)))
        self.own = max(taken, self.own * 0.6)
        self.sharp = self._polish(out, d - out)
        self.left = float(np.sqrt(np.mean(self.sharp ** 2)))
        self.learned += taken > 0.001
        return out

    def _take(self, d: np.ndarray, at: int) -> np.ndarray:
        """Microphone sound that ends at `at`, without his voice; the filter learns from it as it goes."""
        d = d[len(d) % HOP:]
        x = self.ref.read(at - len(d) - HOP - self.shift + MARGIN, len(d) + HOP)
        out = np.empty_like(d)
        for i in range(0, len(d), HOP):
            self.X[1:] = self.X[:-1]
            self.X[0] = np.fft.rfft(x[i:i + 2 * HOP])
            e = d[i:i + HOP] - np.fft.irfft((self.X * self.W).sum(axis=0))[HOP:].astype(np.float32)
            E = np.fft.rfft(np.concatenate([np.zeros(HOP, np.float32), e]))
            pow_x = self.X.real ** 2 + self.X.imag ** 2
            self.N = 0.8 * self.N + 0.2 * (E.real ** 2 + E.imag ** 2)
            mu = self.P / ((pow_x * self.P).sum(axis=0) + self.N + 1e-6)
            G = np.fft.irfft(np.conj(self.X) * mu * E, axis=1)
            G[:, HOP:] = 0
            self.W = (self.W + np.fft.rfft(G, axis=1)).astype(np.complex64)
            W2 = self.W.real ** 2 + self.W.imag ** 2
            self.P = (self.KEEP ** 2 * np.clip(1 - 0.5 * mu * pow_x, 0, 1) * self.P + (1 - self.KEEP ** 2) * W2).astype(np.float32)
            out[i:i + HOP] = e
        return out
