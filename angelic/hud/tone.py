"""The sound of a calm, refined machine mind: any of his voices, brought closer and cleaner, with a trace of a glass room behind it.

An original sound for Angelic (nobody's own voice is copied): less boom and boxiness, crisp consonants, even loudness, and a very short, quiet
shimmer that says "this speaks from the machine". Small enough that every word stays as clear as before.
"""
from __future__ import annotations

import numpy as np

HZ = (60, 90, 140, 220, 400, 700, 1200, 2200, 3200, 5000, 7500, 11000)
DB = (-24, -6, 1.5, 1.0, -2.5, -1.0, 0.0, 1.5, 2.0, 1.0, 1.0, 0.0)
SHIMMER = ((0.0071, 0.13), (0.0113, -0.10), (0.0173, 0.075), (0.0271, -0.05), (0.0397, 0.035))        # (seconds later, how loud)


def machine(pcm: np.ndarray, sr: int) -> np.ndarray:
    """16-bit sound in, 16-bit sound out (a few hundredths of a second longer)."""
    x = pcm.astype(np.float64) / 32768
    if len(x) < sr // 20:
        return pcm
    tail = int(sr * 0.06)
    n = 1 << (len(x) + tail - 1).bit_length()
    spec = np.fft.rfft(x, n)
    f = np.fft.rfftfreq(n, 1 / sr)
    spec *= 10 ** (np.interp(np.log(np.maximum(f, 1)), np.log(HZ), DB) / 20)
    bright = np.clip((f - 500) / 1200, 0, 1)                 # the shimmer is in the upper half only: no mud
    room = sum(g * np.exp(-2j * np.pi * f * d) for d, g in SHIMMER) * bright
    y = np.fft.irfft(spec * (1 + room), n)[:len(x) + tail]
    loud, was = np.sqrt(np.mean(y ** 2)), np.sqrt(np.mean(x ** 2))
    y *= was / max(loud, 1e-9)
    y = np.where(np.abs(y) > 0.8, np.sign(y) * (0.8 + 0.18 * np.tanh((np.abs(y) - 0.8) / 0.18)), y)       # peaks bend instead of breaking
    y[-tail:] *= np.linspace(1, 0, tail)
    return (y * 32767).astype(np.int16)
