"""The voice without internet: Windows' own male voice, made into a sound first and smoothed before it is played.

Straight from Windows it is harsh: hot around 3-5 kHz (the scratch), thin at the bottom, half a decibel from full scale, and
hurried by the speed setting. Here the voice speaks at its own pace, its tone is brought towards the online voice, and the
level is evened out.
"""
from __future__ import annotations

import re
import threading
import time
from xml.sax.saxutils import escape

import numpy as np

from .. import accent

SR_IN, SR = 16000, 48000        # what these voices really are, and what the sound card runs at (so Windows converts nothing)
LOUD, TOP = 10 ** (-18.5 / 20), 10 ** (-3 / 20)        # as loud as the online voice, with room above
NORMAL = 185                    # the speed setting at which the voice keeps its own pace

# How each voice is brought nearer to the online one: pitch steps (24 to an octave), then dB at each of HZ. Measured with both
# saying the same words; about two thirds of the difference, and nothing raised where the voice is mostly noise.
HZ = (100, 200, 350, 500, 800, 1200, 1800, 2500, 3200, 4000, 4800, 5600, 6400, 7200, 7900)
TUNING = {"david": (5, (3, 2, 0, -3, -3, -3, -2, -1, -3, -3, -4, -2, -1, -2, -6)),
          "mark": (-5, (4, 1, -1, -3, -1, -1, -2, 0, -2, -5, -4.5, -4, -4, -4, -6)),
          "zira": (0, (2, 1.5, 0.5, -1, -1.5, -1, -1.5, -2.5, -3.5, -4, -4.5, -4, -4, -5, -7))}
PLACES = (r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech\Voices", r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices")


def _pick(client, name: str):
    """(voice, its description): the wanted one, else another man's. The second place holds newer voices that programs don't list (Mark)."""
    men = []
    for place in PLACES:
        try:
            shelf = client.CreateObject("SAPI.SpObjectTokenCategory")
            shelf.SetId(place, False)
            for v in shelf.EnumerateTokens():
                if (v.GetAttribute("Gender") or "").lower() == accent.GENDER:
                    men.append((v, v.GetDescription()))
        except Exception:
            continue
    if not men:
        raise RuntimeError(f"no {accent.GENDER} Windows voice")
    return next((m for m in men if name.lower() in m[1].lower()), men[0])


def raw(text: str, name: str = "David", wpm: int = NORMAL) -> tuple[np.ndarray, str]:
    """The voice as Windows makes it (16 kHz, -1..1), and which voice it is. Everything is made anew for each call: Windows'
    speech objects freeze when another thread uses them."""
    import comtypes
    import comtypes.client
    comtypes.CoInitialize()
    token, about = _pick(comtypes.client, name)
    voice, out = comtypes.client.CreateObject("SAPI.SpVoice"), comtypes.client.CreateObject("SAPI.SpMemoryStream")
    out.Format.Type = 18                    # 16 kHz, 16 bit, mono
    voice.Voice = token
    voice.AudioOutputStream = out
    voice.Rate = int(np.clip(round(np.log(max(wpm, 40) / NORMAL) / np.log(1.11)), -10, 10))
    pitch = next((t[0] for n, t in TUNING.items() if n in about.lower()), 0)
    clean = escape(re.sub(r"[\x00-\x08\x0b-\x1f]", " ", text))
    voice.Speak(f'<pitch absmiddle="{pitch}">{clean}</pitch>', 8)       # 8: the text is XML
    return np.frombuffer(bytes(out.GetData()), np.int16).astype(np.float64) / 32768, about


def _trim(x: np.ndarray) -> np.ndarray:
    """Without the silence around it (Windows leaves up to 0.8 s at the end)."""
    on = np.flatnonzero(np.abs(x) > 0.004)
    return x[max(0, on[0] - SR_IN // 50):on[-1] + SR_IN // 8] if len(on) else x[:0]


def _tone(x: np.ndarray, gains) -> np.ndarray:
    """The tone set and the sound brought to 48 kHz, both at once: nothing is added above what the voice had."""
    n = -(-(len(x) + SR_IN // 5) // 1600) * 1600        # (some silence, so the end doesn't run into the start)
    spec = np.fft.rfft(x, n)
    hz = np.arange(len(spec)) * SR_IN / n
    spec *= 10 ** (np.interp(np.log(np.maximum(hz, 1)), np.log(HZ), gains) / 20) * np.clip((hz - 30) / 40, 0, 1)
    full = np.zeros(n * 3 // 2 + 1, complex)
    full[:len(spec) - 1] = spec[:-1]
    return np.fft.irfft(full, n * 3)[:len(x) * 3] * 3


def _level(x: np.ndarray) -> np.ndarray:
    """Always the same loudness; peaks are turned down smoothly instead of being cut off."""
    said = x[np.abs(x) > 0.005]
    if not len(said):
        return x
    x = x * min(LOUD / np.sqrt(np.mean(said ** 2)), 4.0)
    hop = SR // 500
    peaks = np.array([np.abs(x[i:i + hop]).max() for i in range(0, len(x), hop)])
    need = np.minimum(1, TOP / np.maximum(peaks, 1e-9))
    low = np.lib.stride_tricks.sliding_window_view(np.pad(need, 6, mode="edge"), 13).min(axis=1)     # 12 ms ahead and after
    soft = np.convolve(np.pad(low, 4, mode="edge"), np.ones(9) / 9, "valid")
    return np.clip(x * np.interp(np.arange(len(x)), (np.arange(len(soft)) + .5) * hop, soft), -TOP, TOP)


def smooth(x: np.ndarray, about: str = "") -> np.ndarray:
    """16 kHz speech from Windows -> 48 kHz, 16 bit, ready to play."""
    x = _trim(x)
    if not len(x):
        return np.zeros(0, np.int16)
    y = _level(_tone(x, next((t[1] for n, t in TUNING.items() if n in about.lower()), (0,) * len(HZ))))
    a, b = min(SR // 200, len(y)), min(SR // 30, len(y))
    y[:a] *= np.linspace(0, 1, a)
    y[-b:] *= np.linspace(1, 0, b)
    return (y * 32767).astype(np.int16)


def make(text: str, name: str = "David", wpm: int = NORMAL, stopped=lambda: False, patience: float = 12) -> tuple[np.ndarray, int] | None:
    """(sound, its rate), or None if it was stopped meanwhile. Raises when Windows can't do it (or hangs)."""
    box: dict = {}

    def work():
        try:
            box["sound"] = smooth(*raw(text, name, wpm))
        except Exception as e:
            box["error"] = e
    t = threading.Thread(target=work, name="offline-voice", daemon=True)
    t.start()
    end = time.time() + patience
    while t.is_alive():
        t.join(0.02)
        if stopped():
            return None
        if time.time() > end:
            raise TimeoutError("the Windows voice didn't answer")
    if "error" in box:
        raise box["error"]
    if not len(box["sound"]):
        raise RuntimeError("the Windows voice made no sound")
    return box["sound"], SR
