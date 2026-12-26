"""Hearing a hand clap or a finger snap, on this laptop only: two of them wake Angelic up, like his name does.

A clap is a sound that starts within a few thousandths of a second, is gone again in a tenth of a second, and is a hiss rather than a tone or a
thump. Speech, music, knocks and beeps each fail one of these. Typing sounds much the same, so whatever comes together with a key or a mouse
button doesn't count. What counts is the pattern: so many claps in rhythm, with silence before and after (so not applause either).
"""
from __future__ import annotations

import collections
import logging
import re
import time

import numpy as np

log = logging.getLogger("angelic.claps")
SR, HOP = 16000, 32                         # looked at in steps of 2 ms
GAP = (0.12, 0.80)                          # seconds between two claps of one pattern
ALONE = 0.60                                # nothing like it for so long before the first
AFTER = 0.40                                # and after the last
MODES = ("off", "also", "only")


def input_age() -> float:
    """Seconds since a key or a mouse button was last used (Windows counts it, whichever program is in front)."""
    try:
        import ctypes

        class Info(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint), ("tick", ctypes.c_uint)]
        i = Info(ctypes.sizeof(Info), 0)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(i)):
            return ((ctypes.windll.kernel32.GetTickCount() - i.tick) & 0xFFFFFFFF) / 1000
    except (AttributeError, OSError):
        pass
    return 1e6


class Claps:
    """feed() takes the microphone's frames (16 kHz, int16) and says how many seconds ago the last clap was when the pattern is complete."""

    def __init__(self, times: int = 2, ref: dict | None = None, touched=input_age):
        self.times, self.touched = max(1, min(3, int(times or 2))), touched
        self.ref = ref or {}                                   # what this user's own claps are like (learn)
        self.x = np.zeros(0, np.float32)
        self.last = 0.0
        self.env = np.zeros(0, np.float32)
        self.loud = np.zeros(0, np.float32)                    # how loud it was in the last 3 s, low sounds (vowels) too
        self.base = self.done = 0                              # the number of the first hop kept / of the next one to judge
        self.noise = 0.002
        self.hits: collections.deque = collections.deque(maxlen=12)       # (time, peak, centre of its sound, "clap"/"snap")
        self.spoilt = -9.0                                     # when a loud sound that was no clap was last heard
        self.heard: list | None = None                         # while learning: every sharp sound, with why it did or didn't count
        self.fired = 0

    def reset(self):
        self.hits.clear()

    def feed(self, frame: np.ndarray) -> float | None:
        y = np.asarray(frame, np.float32) / 32768.0
        d = np.empty_like(y)
        d[0], d[1:] = y[0] - 0.95 * self.last, y[1:] - 0.95 * y[:-1]          # (the low rumble of a room goes)
        self.last = float(y[-1])
        n = len(d) // HOP
        e = np.sqrt((d[: n * HOP].reshape(n, HOP) ** 2).mean(axis=1))
        self.loud = np.concatenate([self.loud, np.sqrt((y[: n * HOP].reshape(n, HOP) ** 2).mean(axis=1))])[-1500:]
        self.x, self.env = np.concatenate([self.x, y[: n * HOP]]), np.concatenate([self.env, e])
        self.noise = 0.97 * self.noise + 0.03 * min(float(np.median(e)), 0.02)
        end = self.base + len(self.env)
        for h in range(max(self.done, self.base + 30), end - 46):
            self._judge(h)
        self.done = max(self.done, end - 46)
        cut = max(0, len(self.env) - 200)                      # the last 0.4 s are enough
        if cut:
            self.env, self.x, self.base = self.env[cut:], self.x[cut * HOP:], self.base + cut
        return self._pattern(self.done * HOP / SR)

    # ── one sound ──
    def _judge(self, h: int):
        i, e = h - self.base, self.env
        peak = float(e[i])
        if peak < max(self.ref.get("floor", 0.006), 6 * self.noise) or peak < float(e[i - 5: i + 26].max()):
            return
        why, t = "", h * HOP / SR
        before = float(np.median(e[i - 30: i - 6]))
        near, late = float(e[i + 15: i + 25].mean()), float(e[i + 30: i + 45].mean())
        if peak < 5 * before or float(e[i - 12: i - 6].max()) > 0.4 * peak:
            why = "it swells up, or the room is loud"
        elif near > self.ref.get("near", 0.5) * peak or late > self.ref.get("late", 0.27) * peak:
            why = "it goes on too long"
        a = max(0, i * HOP - 48)
        w = self.x[a: a + 512]
        p = np.abs(np.fft.rfft(w * np.hanning(len(w)), 512)) ** 2 + 1e-12
        f = np.arange(len(p)) * SR / 512
        centre, low, tone = float((p * f).sum() / p.sum()), float(p[f < 600].sum() / p.sum()), float(np.sort(p)[-3:].sum() / p.sum())
        if not why and (low > 0.6 or centre < self.ref.get("centre", 1000)):
            why = "it is a thump"
        elif not why and tone > 0.8:
            why = "it is a tone"
        kind = "snap" if centre > 2700 and float(e[i + 5: i + 10].mean()) < 0.35 * peak else "clap"
        if self.heard is not None:
            self.heard.append({"at": round(t, 2), "peak": round(peak, 4), "centre": round(centre), "near": round(near / peak, 2), "late": round(late / peak, 2),
                               "over": round(peak / max(before, 1e-5)), "why": why, "kind": kind})
        if self.hits and t - self.hits[-1][0] < 0.16 and peak < 0.5 * self.hits[-1][1]:
            return                                             # its own echo from the walls
        if why:
            if peak > 0.02:
                self.spoilt = t
            return
        if self.touched() < 0.35 + 0.1:                        # (judged a tenth of a second after it sounded)
            log.debug("a sharp sound together with a key or a click: not a clap")
            self.spoilt = t
            return
        if self.hits and t - self.hits[-1][0] < GAP[0]:
            if t - self.hits[-1][0] > 0.03:                    # two hands never clap that fast: a rattle, or something that bounces
                self.spoilt = t
            return
        self.hits.append((t, peak, centre, kind))

    def _talk(self, run: list) -> bool:
        """Is there more to hear around them than their own echo? Somebody saying "tick tock" has vowels in between."""
        end = self.base + len(self.env)                        # the number of the hop after the last one kept
        at = lambda t: len(self.loud) - (end - int(t * SR / HOP))
        tops = [float(self.loud[max(0, at(x[0]) - 4): at(x[0]) + 8].max(initial=0)) for x in run]
        keep = np.ones(len(self.loud), bool)
        keep[: max(0, at(run[0][0] - ALONE))] = keep[max(0, at(run[-1][0] + 0.3)):] = False
        for x in run:
            keep[max(0, at(x[0]) - 5): at(x[0]) + 65] = False
        rest = self.loud[keep]
        return bool(len(rest)) and float((rest > max(0.22 * min(tops), 0.002)).mean()) > 0.10

    # ── so many in rhythm, and nothing else ──
    def _pattern(self, now: float) -> float | None:
        got = [x for x in self.hits if x[0] > now - 4]
        if not got or now - got[-1][0] < (AFTER if len(got) >= self.times else GAP[1] + 0.05):      # (there may be another one coming)
            return None
        run = [got[-1]]
        for x in reversed(got[:-1]):
            if run[0][0] - x[0] > ALONE:
                if run[0][0] - x[0] <= GAP[1] and len(run) < self.times:
                    run.insert(0, x)
                    continue
                break
            run.insert(0, x)
        self.hits.clear()
        if len(run) != self.times:
            log.debug("%d in a row, not %d", len(run), self.times)
            return None
        if run[0][0] - ALONE < self.spoilt < run[-1][0] + 0.02:
            log.debug("a clap in the middle of other noise: not counted")
            return None
        if self._talk(run):
            log.debug("claps in the middle of talk or music: not counted")
            return None
        peaks, centres = [x[1] for x in run], [x[2] for x in run]
        gaps = np.diff([x[0] for x in run])
        if max(peaks) > 5 * min(peaks) or max(centres) > 2.2 * min(centres) or len(gaps) and (gaps.min() < GAP[0] or gaps.max() > GAP[1] or gaps.max() > 1.8 * gaps.min()):
            log.debug("two sharp sounds that aren't alike")
            return None
        self.fired += 1
        log.info("heard %d %s%s", len(run), run[-1][3], "s" if len(run) > 1 else "")
        return now - run[-1][0]


def fit(heard: list[dict]) -> dict:
    """The limits that take in this user's own claps and snaps, within what still tells them from other sounds. {} = nothing heard."""
    ok = [h for h in heard if h["over"] >= 5 and h["centre"] >= 700 and h["late"] <= 0.42 and h["why"] not in ("it is a tone",)]
    if not ok:
        return {}
    return {"floor": round(min(0.012, max(0.003, 0.35 * min(h["peak"] for h in ok))), 4),
            "near": round(min(0.6, max(0.5, 1.2 * max(h["near"] for h in ok))), 2),
            "late": round(min(0.34, max(0.27, 1.2 * max(h["late"] for h in ok))), 2),
            "centre": round(max(850, min(1000, 0.75 * min(h["centre"] for h in ok))))}


# ── in the user's own words ──
_C = r"(?:clap(?:s|ping|ped)?|snap(?:s|ping|ped)?|double.?(?:clap|snap)|finger.?snap(?:s|ping)?|hand.?claps?)"
_I = rf"(?:i|i'?ve|you hear (?:me |my |a |an |the |two )*|me|my|a|two|the)\b[\w ']{{0,24}}?\b{_C}\b"
_H = r"(?:listen|hear|answer|respond|reply|react|talk|wake(?: up)?|start listening|pay attention|activate|use)"
_LEAD = r"^\W*(?:(?:angelic|please|abeg|ok(?:ay)?|now|and|so|just|always|i (?:said|want you to|need you to)|you (?:should|must|can|will)|can you|could you|let'?s|from now on|starting now)\W+)*"
_WHEN = r"(?:when(?:ever)?|if|any ?time|every ?time|each time|once|after|as soon as|at|on|to)"
ONLY = re.compile(_LEAD + rf"(?:only {_H}\b[\w ']{{0,30}}?\b{_WHEN} {_I}|{_H}\b[\w ']{{0,30}}?\bonly {_WHEN} {_I}|(?:don'?t|do not|never|stop) {_H}(?:ing)?\b[\w ']{{0,30}}?\b(?:until|unless|before|except {_WHEN}|if i (?:don'?t|haven'?t)) (?:{_I}|{_C}\b))", re.I)
OFF = re.compile(_LEAD + rf"(?:(?:stop|quit|no more|don'?t|do not|never) (?:listen(?:ing)?|wait(?:ing)?|wak(?:e|ing)(?: up)?|react(?:ing)?|respond(?:ing)?|us(?:e|ing))\b[\w ']{{0,20}}?\b(?:to|for|by|with|on|at|when|if)?\b[\w ']{{0,12}}?\b{_C}\b|"
                 rf"(?:turn|switch) off\b[\w ']{{0,20}}\b{_C}\b|(?:turn|switch) (?:the |my |your )?{_C}\b[\w ']{{0,24}}\boff\b|{_H}\b[\w ']{{0,20}}?\bwithout (?:me |my |a |any |the )?{_C}\b|"
                 rf"(?:i|you) (?:don'?t|do not|no longer) (?:need|have) (?:to |for me to |a |any |the )*{_C}\b)", re.I)
ON = re.compile(_LEAD + rf"(?:{_H}\b[\w ']{{0,30}}?\b{_WHEN} {_I}|(?:when(?:ever)?|if|any ?time|every ?time|once) i {_C}\b[\w ,']{{0,30}}?\b{_H}\b|(?:turn|switch) on\b[\w ']{{0,20}}\b{_C}\b|(?:turn|switch) (?:the |my |your )?{_C}\b[\w ']{{0,24}}\bon\b|"
                rf"(?:start|enable|activate|use) (?:listening (?:for|to) )?(?:my |the |a )?{_C}\b)", re.I)
LEARN = re.compile(_LEAD + rf"(?:learn|test|check|try|practi[sc]e|calibrate)\b[\w ']{{0,16}}\b{_C}\b", re.I)
TIMES = re.compile(rf"\b(?:(one|once|single|1)|(two|twice|double|2)|(three|thrice|triple|3)) ?(?:hand |finger )?{_C}\b|\b{_C}\b(?: my (?:hands?|fingers?))? (?:(once|one time)|(twice|two times)|(three times|thrice))\b", re.I)


def times(text: str) -> int:
    m = TIMES.search(text or "")
    return next((i % 3 + 1 for i, g in enumerate(m.groups()) if g), 0) if m else 0


def order(text: str) -> tuple[str, int] | None:
    """("only" | "also" | "off" | "learn" | "times", how many claps or 0) when the user sets this; None = it is about something else."""
    t = re.sub(r"\s+", " ", (text or "").replace("\u2019", "'")).strip()
    if len(t) > 200 or not re.search(_C, t, re.I) or re.search(r"\b(?:skill|video|picture|photo|snap ?(?:shot|chat)|window|side by side|corner|song|music|why|write|code)\b", t, re.I):
        return None
    if re.match(r"\W*(?:why|what|how|do|does|did|is|are|who)\b(?! not\b)", t, re.I) and not re.match(r"\W*do not\b", t, re.I):
        return None
    n = times(t)
    for name, rx in (("learn", LEARN), ("only", ONLY), ("off", OFF), ("also", ON)):
        if rx.match(t):
            return name, n
    if n and re.search(r"\b(?:is enough|instead|will do|should do)\b", t, re.I):
        return "times", n
    return None


def learn(hud) -> str:
    """They clap and snap after the beep; the limits are set to what this microphone makes of it."""
    from .speak import chime
    ears = hud.listener
    if not ears.mic_ok:
        return "I can't hear anything: no microphone is available."
    hud.emit(type="reply", text="After the beep: clap twice, wait a second, then snap your fingers twice. You have 8 seconds.")
    hud.speaker.say("After the beep, clap twice, wait a second, then snap your fingers twice.")
    hud.set_state("listening")
    chime(True)
    time.sleep(0.35)
    was, ears.claps = ears.claps, None
    try:
        audio = ears.capture(8.0)
    finally:
        ears.claps = was
        ears.resume()
    return learn_from(hud, audio)


def learn_from(hud, audio: np.ndarray) -> str:
    c = Claps(touched=lambda: 1e6)
    c.heard = []
    x = np.concatenate([np.zeros(6400, np.int16), audio, np.zeros(6400, np.int16)])
    for i in range(0, len(x) - 1279, 1280):
        c.feed(x[i: i + 1280])
    ref = fit(c.heard)
    log.info("learning claps: %s -> %s", c.heard, ref)
    if len([h for h in c.heard if h["over"] >= 5]) < 2 or not ref:
        return ("I didn't hear any clap or snap" + (f", only {len(c.heard)} other sharp sounds" if c.heard else "") + ". Come a little closer to the laptop and try again. "
                "If it stays like this, this laptop's microphone filters such sounds out (Windows sound settings, the microphone's enhancements).")
    hud._state_set("clap_ref", ref)
    now = Claps(ref=ref, touched=lambda: 1e6)
    now.heard = []
    for i in range(0, len(x) - 1279, 1280):
        now.feed(x[i: i + 1280])
    good = [h["kind"] for h in now.heard if not h["why"]]
    hud.set_claps(hud._state_get("claps") or "off", 0)         # with the new limits from now on
    return f"I heard {len(good)} sharp sounds ({good.count('clap')} claps, {good.count('snap')} snaps) and will know them again."
