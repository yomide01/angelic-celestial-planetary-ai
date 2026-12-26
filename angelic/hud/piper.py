"""The voice without internet: "John", a small neural voice (Piper, 19 MB, public domain recordings) that runs on this laptop.

The engine wants speech sounds, not letters. Windows' own voice says which sounds a sentence has (in about 0.02 s, without making
a noise), so nothing else is needed. It gives no stress marks, so those are worked out here; and since the sounds are ours
to choose, the same man can speak American, British or Nigerian English.
"""
from __future__ import annotations

import ctypes
import logging
import re
import threading
import time
from ctypes import wintypes as w

import numpy as np

from ..config import DATA

log = logging.getLogger("angelic.speak")
FOLDER = DATA / "models" / "piper"
SR = 48000
_LOCK = threading.Lock()
_ENGINE: list = []

# Windows' numbers for American sounds, as the voice was taught to read them
_SOUND = dict(zip(range(10, 50), "ɑː æ ʌ ɔː aʊ ə aɪ b tʃ d ð ɛ ɚ eɪ f ɡ h ɪ iː dʒ k l m n ŋ oʊ ɔɪ p ɹ s ʃ t θ ʊ uː v w j z ʒ".split()))
_VOWELS = {"ɑː", "æ", "ʌ", "ɔː", "aʊ", "ə", "aɪ", "ɛ", "ɚ", "eɪ", "ɪ", "iː", "oʊ", "ɔɪ", "ʊ", "uː"}
_WEAK = {"ə", "ɚ"}
_SMALL = set("""a an the and or but nor of to in on at by for from with as is are was were be been am do does did has have had will would shall should
can could may might must that this these those it its he she they them their his her him we us our you your i me my so than then if not there some
i'm you're it's we're they're i've you've i'll you'll that's""".split())
_BATH = re.compile(r"^(?:ask\w*|after\w*|answer\w*|can't|class\w*|last\w*|past|path\w*|bath\w*|half|laugh\w*|danc\w*|chanc\w*|exampl\w*|fast\w*|glass\w*|master\w*|"
                   r"grass|pass|passed|passing|password\w*|plant\w*|rather|basket\w*|branch\w*|france|advance\w*|command\w*|demand\w*|castle|draft\w*|staff\w*|task\w*|disaster\w*|"
                   r"calm\w*|aunt|cast\w*|vast|shan't|graph\w*|photograph)$", re.I)


class _Event(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_uint16), ("ptype", ctypes.c_uint16), ("stream", ctypes.c_ulong), ("offset", ctypes.c_ulonglong),
                ("wp", ctypes.c_size_t), ("lp", ctypes.c_ssize_t)]


def _source():
    """Windows' ISpEventSource, which its own type library leaves out."""
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    class ISpEventSource(IUnknown):
        _iid_ = GUID("{BE7A9CCE-5F9E-11D2-960F-00C04F8EE628}")
        _methods_ = [COMMETHOD([], HRESULT, "SetNotifySink", (["in"], ctypes.c_void_p, "a")),
                     COMMETHOD([], HRESULT, "SetNotifyWindowMessage", (["in"], w.HWND, "a"), (["in"], w.UINT, "b"), (["in"], w.WPARAM, "c"), (["in"], w.LPARAM, "d")),
                     COMMETHOD([], HRESULT, "SetNotifyCallbackFunction", (["in"], ctypes.c_void_p, "a"), (["in"], w.WPARAM, "c"), (["in"], w.LPARAM, "d")),
                     COMMETHOD([], HRESULT, "SetNotifyCallbackInterface", (["in"], ctypes.c_void_p, "a"), (["in"], w.WPARAM, "c"), (["in"], w.LPARAM, "d")),
                     COMMETHOD([], HRESULT, "SetNotifyWin32Event"),
                     COMMETHOD([], HRESULT, "WaitForNotifyEvent", (["in"], w.DWORD, "ms")),
                     COMMETHOD([], ctypes.c_void_p, "GetNotifyEventHandle"),
                     COMMETHOD([], HRESULT, "SetInterest", (["in"], ctypes.c_ulonglong, "a"), (["in"], ctypes.c_ulonglong, "b")),
                     COMMETHOD([], HRESULT, "GetEvents", (["in"], ctypes.c_ulong, "n"), (["in"], ctypes.POINTER(_Event), "ev"), (["in"], ctypes.POINTER(ctypes.c_ulong), "got"))]
    return ISpEventSource


def sounds(text: str) -> list[tuple[str, list[str]]]:
    """[(what is written, its sounds)] for each word, as Windows' American man would say it."""
    import comtypes
    import comtypes.client
    comtypes.CoInitialize()
    voice, out = comtypes.client.CreateObject("SAPI.SpVoice"), comtypes.client.CreateObject("SAPI.SpMemoryStream")
    out.Format.Type = 18
    for t in voice.GetVoices():
        if "David" in t.GetDescription():       # (the sound numbers are American English's)
            voice.Voice = t
            break
    voice.AudioOutputStream = out
    src = voice.QueryInterface(_source())
    want = 1 << 5 | 1 << 6 | 1 << 30 | 1 << 33          # words and sounds (and the two bits Windows insists on)
    src.SetInterest(want, want)
    voice.Speak(text, 16)               # 16: plain text, not XML
    buf, n, got = (_Event * 256)(), ctypes.c_ulong(), []
    while True:
        src.GetEvents(256, buf, ctypes.byref(n))
        if not n.value:
            break
        for e in buf[:n.value]:
            if e.kind == 5:
                got.append([e.lp, e.wp, []])
            elif e.kind == 6 and got and (e.lp & 0xFFFF) in _SOUND:
                got[-1][2].append(_SOUND[e.lp & 0xFFFF])
    return [(text[a:a + n], p) for a, n, p in got]


def stressed(word: str, p: list[str]) -> tuple[int, int]:
    """Which sound carries the word's main stress, and which a second one (-1 = none)."""
    v = [i for i, s in enumerate(p) if s in _VOWELS]
    if not v or word.lower() in _SMALL:
        return -1, -1
    if len(v) == 1:
        return v[0], -1
    main = None
    tail = "".join(p)
    if len(v) >= 2 and re.search(r"[ʃʒ]ən(?:z|əl)?$", tail):                      # in-for-MA-tion
        main = v[-3] if tail.endswith("əl") and len(v) > 2 else v[-2]
    elif len(v) >= 3 and re.search(r"(?:ɪ|ə)tiː(?:z)?$", tail):                   # elec-TRI-city
        main = v[-3]
    elif len(v) >= 3 and re.search(r"(?:ɪk|ɪkəl|ɪks)$", tail):                    # fan-TAS-tic
        main = v[-3] if tail.endswith("əl") else v[-2]
    if main is None or p[main] in _WEAK:
        full = [i for i in v if p[i] not in _WEAK]
        main = full[0] if full else v[0]
        if len(full) > 1 and full[0] == v[0] and p[full[0]] == "ɪ" and re.match(r"(?:re|de|be|pre|in(?!t|d)|en|ex|im)", word, re.I) and v.index(full[1]) == 1:
            main = full[1]              # re-MEM-ber, be-LIEVE
    second = next((i for i in v if p[i] not in _WEAK and abs(v.index(i) - v.index(main)) >= 2), -1)
    return main, second


def _british(word: str, p: list[str]) -> list[str]:
    out = []
    for i, s in enumerate(p):
        after = p[i + 1] if i + 1 < len(p) else ""
        if s == "ɹ" and after not in _VOWELS:           # the r of "car", "hard" isn't said
            if out and out[-1] in ("ɪ", "ɛ", "ʊ", "aʊ", "aɪ", "iː"):
                out.append("ə")
            continue
        if s == "æ" and _BATH.match(word):
            s = "ɑː"
        elif s == "ɑː" and after != "ɹ" and "o" in word.lower():
            s = "ɔ"                                     # "lot", "not": short and round
        elif s == "oʊ":
            s = "əʊ"
        out.append(s)
    return out


def _nigerian(word: str, p: list[str]) -> list[str]:
    swap = {"θ": "t", "ð": "d", "eɪ": "eː", "oʊ": "oː", "ʌ": "ɔ", "ɪ": "i"}
    out = []
    for i, s in enumerate(p):
        after = p[i + 1] if i + 1 < len(p) else ""
        if s == "ɹ" and after not in _VOWELS:
            continue
        out.append(swap.get(s, s))
    return out


def written(text: str, accent: str = "american") -> list[str]:
    """The sentence as the voice reads it, one string a sentence."""
    said, at, out = sounds(text), 0, ""
    for word, p in said:
        main, second = stressed(word, p)
        bare = ["ɜː" if i == main and s == "ɚ" else s for i, s in enumerate(p)]
        marks = {i: m for i, m in ((second, "ˌ"), (main, "ˈ")) if i >= 0}
        if accent in ("british", "nigerian"):
            bare, marks = _changed(_british if accent == "british" else _nigerian, word, bare, marks)
        bare = ["a" if s == "æ" else s for s in bare]           # (he says æ like the u of "bus": 10 of 17 words understood, with a all 17)
        weak_er = {"british": "ə", "nigerian": "a"}.get(accent)
        if weak_er:
            bare = [weak_er if s == "ɚ" else s for s in bare]
        start = text.find(word, at)
        gap = text[at:start] if start >= 0 else " "
        out += _pause(gap) if out else ""
        out += "".join(marks.get(i, "") + s for i, s in enumerate(bare))
        at = start + len(word) if start >= 0 else at
    out += _pause(text[at:]).rstrip() or ""
    out = out if out[-1:] in ".?!" else out + "."
    return [s.strip() for s in re.findall(r"[^.?!]+[.?!]+", out) if re.search(r"\w", s)]


def _changed(change, word: str, bare: list[str], marks: dict[int, str]) -> tuple[list[str], dict[int, str]]:
    """The word in another accent, the stress still on the same vowel (vowels are never dropped or added before it, only r's)."""
    new = change(word, bare)
    vowels = _VOWELS | {"əʊ", "ɔ", "eː", "oː", "i", "ɜː"}
    old_v = [i for i, s in enumerate(bare) if s in vowels]
    new_v = [i for i, s in enumerate(new) if s in vowels and not (s == "ə" and i and new[i - 1] in ("ɪ", "ɛ", "ʊ", "aʊ", "aɪ", "iː") and bare.count("ə") < new.count("ə"))]
    where = {}
    for i, m in marks.items():
        k = old_v.index(i) if i in old_v else 0
        if k < len(new_v):
            where[new_v[k]] = m
    return new, where


def _pause(gap: str) -> str:
    """What stands between two words: a stop, a comma or a space."""
    m = re.search(r"[.?!]", gap)
    if m:
        return m.group() + " "
    return ", " if re.search(r"[,;:()\u2013\u2014]| - |\n", gap) else " "


def installed() -> bool:
    return next(FOLDER.glob("vits*/*.onnx"), None) is not None


def load():
    """The voice in memory (once)."""
    with _LOCK:
        if not _ENGINE:
            import sherpa_onnx as so
            root = next(FOLDER.glob("vits*/*.onnx")).parent
            t = time.time()
            vits = so.OfflineTtsVitsModelConfig(model=str(next(root.glob("*.onnx"))), tokens=str(root / "tokens.txt"), noise_scale=0.55, noise_scale_w=0.65)
            _ENGINE.append(so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(vits=vits, num_threads=2))))
            log.info("offline voice John loaded in %.1fs", time.time() - t)
    return _ENGINE[0]


def make(text: str, accent: str = "american", pace: float = 1.0, stopped=lambda: False) -> tuple[np.ndarray, int]:
    """(sound, 48000), or raises. `pace`: 1.1 = a tenth quicker."""
    import sherpa_onnx as so
    lines = written(text, accent)
    if not lines:
        raise RuntimeError("nothing to say")
    tts, parts = load(), []
    for line in lines:
        if stopped():
            break
        g = so.GenerationConfig()
        g.speed = float(pace)
        g.phoneme_codepoints = [[ord(c) for c in line]]
        a = tts.generate("", g)
        x = np.asarray(a.samples, np.float64)
        if len(x):
            parts += [x, np.zeros(int(a.sample_rate * 0.16))]
    if not parts:
        raise RuntimeError("the offline voice made no sound")
    return finish(np.concatenate(parts[:-1]), a.sample_rate), SR


def finish(x: np.ndarray, sr: int) -> np.ndarray:
    """To the sound card's 48 kHz, always equally loud, soft at both ends."""
    from . import offline_voice as ov
    n = -(-len(x) // 441) * 441
    spec = np.fft.rfft(x, n)
    m = n * SR // sr
    full = np.zeros(m // 2 + 1, complex)
    full[:len(spec) - 1] = spec[:-1]
    y = ov._level(np.fft.irfft(full, m)[:len(x) * SR // sr] * m / n)
    a, b = min(240, len(y)), min(1600, len(y))
    y[:a] *= np.linspace(0, 1, a)
    y[-b:] *= np.linspace(1, 0, b)
    return (y * 32767).astype(np.int16)
