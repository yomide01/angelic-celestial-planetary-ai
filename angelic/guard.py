"""Guarding the laptop while its owner sleeps or is away: he warns whoever comes and wakes the owner.

Four ways to notice somebody, because one is not enough (a face can't be seen in the dark):
  - a face near the laptop that isn't the owner's (offline face recognition),
  - something big moving right in front of it (a first time: a loud spoken warning; still there: the siren),
  - the keyboard, touchpad or mouse being touched,
  - the charger being pulled out.
A quiet guard (the user wants no noise) notices the same things, but makes no sound and shows nothing: it takes a picture with the time each
time and tells its owner when they are back.

Where the owner's own face is in view, nothing rings. The siren is made here and played at full volume; the words come in between.
"""
from __future__ import annotations

import collections
import datetime
import json
import logging
import re
import threading
import time

import numpy as np

from .config import DATA

log = logging.getLogger("angelic.guard")
STATE = DATA / "guard.json"                 # until when he guards: a restart in between doesn't end it
SIREN = DATA / "siren.wav"
SETTLE = 15.0                               # seconds to walk away from the laptop after asking

_PLACE = r"(?:laptop|computer|pc|system|room|environment|surroundings?|place|house|things|stuff|bed|door|here|desk|machine)"
_WATCH = r"(?:watch(?:ing)?(?: over| out)?|guard(?:ing)?|keep(?:ing)? (?:an? )?(?:eyes?|watch|guard)(?: on| over| of)?|look(?:ing)? after|protect(?:ing)?|monitor(?:ing)?|secure|stand guard|be (?:my|the) (?:cctv|security|guard|watch ?(?:man|dog))|take care of)"
_AWAY = r"(?:sleep(?:ing)?|asleep|nap|bed|away|going out|go out|step(?:ping)? out|leav(?:e|ing)|gone|not (?:here|around)|be back|bath(?:room|e)?|toilet|night|rest)"
_SOMEBODY = r"(?:some(?:one|body)|any(?:one|body)|a (?:person|stranger|thief)|people|thie(?:f|ves)|intruders?|my (?:(?:little |big |junior |elder |older |younger )?(?:brother|sister|siblings?|mum|mom|dad|friend|roommate|cousin|room mate)s?)|he|she|they|who ?ever)"
_COMES = r"(?:comes?|coming|gets?|goes|walks?|is|enters?|touch(?:es)?|approach(?:es)?|sits?|tries|wants?|opens?|uses?|takes?|steals?|near)"
_NOISE = r"(?:alarm|siren|loud(?:ly)?|noise|noisy|alert|warn|scream|shout|wake|sound|ring|notify|buzz|call me)"
_NOT = re.compile(r"^\W*(?:angelic\W+)?(?:why|what|when|where|who|how|did|do|does|is|are|was|were|have|has|you did|stop|don'?t|if i)\b|\b(?:email|e-mail|mail|message|chat|online|website|app|file|folder|chart|market|price|video|movie|film|youtube|download|battery)s?\b", re.I)


def wanted(text: str) -> bool:
    """"Keep watch of my laptop, I want to sleep, sound me with loud noise if anyone comes": any way of saying it."""
    t = re.sub(r"\s+", " ", text or "").strip()
    if not 8 <= len(t) <= 400 or _NOT.search(t):
        return False

    def has(p):
        return re.search(rf"\b{p}\b", t, re.I) is not None
    watch, place, away = has(_WATCH), has(_PLACE), has(_AWAY)
    comes = re.search(rf"\b{_SOMEBODY}\b(?: else)?[\w ',]{{0,25}}?\b{_COMES}\b", t, re.I) is not None
    if re.search(r"\b(?:cctv|watch ?dog|security (?:guard|man|camera))\b", t, re.I) and re.search(r"\bbe\b|\bact\b|\bturn\b", t, re.I):
        return True
    return bool(watch and place and (away or comes or has(_NOISE) or re.search(r"\bguard|\bprotect", t, re.I)) or comes and has(_NOISE) and (watch or place or away or has("close|near|touch(?:es)?|me up")))


# ── what the camera, the keys and the charger tell ──
def small(frame) -> np.ndarray:
    """The picture as 32 x 24 grey blocks, its overall brightness taken out: a lamp or the exposure isn't movement."""
    g = frame if frame.ndim == 2 else frame.mean(axis=2)
    h, w = g.shape[0] // 24 * 24, g.shape[1] // 32 * 32
    s = g[:h, :w].reshape(24, h // 24, 32, w // 32).mean(axis=(1, 3))
    return s - s.mean()


def moved(a: np.ndarray, b: np.ndarray) -> float:
    """How much of the picture changed (0..1). In the dark everything is fainter, so the bar comes down with the contrast."""
    bar = max(3.5, min(16.0, 0.35 * float(max(a.std(), b.std()))))
    return float((np.abs(a - b) > bar).mean())


class Signs:
    """Takes what was noticed twice a second and says what to do: "", "warn" (words) or "ring" (the siren), and why."""

    def __init__(self, now: float):
        self.start, self.quiet_until = now, now + SETTLE
        self.faces: collections.deque = collections.deque(maxlen=6)
        self.moves: collections.deque = collections.deque(maxlen=6)
        self.before: collections.deque = collections.deque(maxlen=5)      # compared with 2 s ago: someone slow is noticed too
        self.warned = -1e9
        self.owner_at = -1e9
        self.plugged: bool | None = None
        self.touched_at: float | None = None

    def look(self, now: float, *, stranger: bool = False, owner: bool = False, picture=None, touched: bool = False, plugged: bool | None = None) -> tuple[str, str]:
        was, self.plugged = self.plugged, plugged
        change = moved(self.before[0], picture) if picture is not None and self.before else 0.0
        if picture is not None:
            self.before.append(picture)
        if owner:
            self.owner_at = now
        if now < self.quiet_until:
            self.faces.clear()
            self.moves.clear()
            self.touched_at = None
            return "", ""
        mine = now - self.owner_at < 6
        self.faces.append(stranger)
        self.moves.append(change > 0.22)
        if sum(self.faces) >= 3:                                   # three looks out of six: not one bad picture
            return self._ring(now, "I see somebody who isn't you")
        if mine:
            self.touched_at = None
        elif touched and self.touched_at is None:
            self.touched_at = now                                  # first a moment to see whether it's the owner
        if self.touched_at is not None and now - self.touched_at >= 2.5:
            self.touched_at = None
            return self._ring(now, "somebody is touching the laptop")
        if was and plugged is False and not mine:
            return self._ring(now, "the charger was pulled out")
        if sum(self.moves) >= 3 and not mine:
            self.moves.clear()
            if now - self.warned < 40:
                return self._ring(now, "somebody is moving right in front of the laptop")
            self.warned, self.quiet_until = now, now + 6           # time to walk away again
            return "warn", "something big moved in front of the laptop"
        return "", ""

    def _ring(self, now: float, why: str):
        self.faces.clear()
        self.moves.clear()
        return "ring", why


def siren() -> str:
    """A two-tone siren that rises and falls, as loud as a file can be (made once)."""
    if not SIREN.exists():
        import wave
        sr, sec = 44100, 4.0
        t = np.arange(int(sr * sec)) / sr
        f = 1150 + 650 * np.sin(2 * np.pi * 1.5 * t - np.pi / 2)             # swept through what small speakers and ears do best
        x = np.sign(np.sin(2 * np.pi * np.cumsum(f) / sr)) * .55 + np.sin(2 * np.pi * np.cumsum(f * 1.5) / sr) * .45
        x *= np.where((t * 6) % 1 < .88, 1.0, .25)
        SIREN.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(SIREN), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes((np.clip(x, -1, 1) * 32700).astype(np.int16).tobytes())
    return str(SIREN)


def pictures() -> list:
    """The pictures taken on guard, oldest first."""
    return sorted((DATA / "captures" / "guard").glob("*.jpg"))


def _take(jpg, img) -> str:
    """Keep this moment: with its time in the name, and as the latest one."""
    folder = DATA / "captures" / "guard"
    folder.mkdir(parents=True, exist_ok=True)
    data, p = jpg(img, 88), folder / f"{datetime.datetime.now():%Y-%m-%d %H.%M.%S}.jpg"
    p.write_bytes(data)
    (DATA / "captures" / "guard_latest.jpg").write_bytes(data)
    return p.name


def _tell_owner(ctx, hud, came: list[str], shots: int) -> None:
    """The quiet guard's report, once its owner is back."""
    many = len(came) > 6
    text = (f"Welcome back. While you were away I noticed something {len(came)} time{'s' * (len(came) != 1)}: {'; '.join(came[:6])}{'; and more' if many else ''}. "
            + (f"I took {shots} picture{'s' * (shots != 1)}, without a sound. Say \"show me the guard picture\" to see the last one. " if shots else "My camera saw nothing, so there is no picture. ")
            + "I'm still on guard; say \"stop guarding\" to end it.")
    log.info("guard: reported to the owner")
    ctx.memory.add_message("assistant", text)
    if hud is not None:
        hud.emit(type="reply", text=text)
        hud._announce(text.replace(" (", ", ").replace(")", ""))


def quiet_before() -> bool | None:
    """Was the guard from before a restart a quiet one?"""
    try:
        return json.loads(STATE.read_text(encoding="utf-8")).get("quiet")
    except (OSError, ValueError, AttributeError):
        return None


def remember(until: float | None, quiet: bool | None = None):
    try:
        if until is None:
            STATE.unlink(missing_ok=True)
        else:
            STATE.write_text(json.dumps({"until": until, "quiet": quiet}), encoding="utf-8")
    except OSError:
        log.info("couldn't keep the guard's end time")


def carry_on() -> None:
    """I am about to restart by myself (my display broke down): the new me goes straight back on guard, without a question."""
    secs = left()
    if secs:
        try:
            STATE.write_text(json.dumps({"until": time.time() + secs, "quiet": quiet_before(), "by_myself": time.time()}), encoding="utf-8")
        except OSError:
            log.info("couldn't leave a note for the new me")


def restarted_by_myself() -> bool:
    """Was it me who restarted, a moment ago? After anything else (closed, a crash, the laptop off) the camera waits for the user's yes."""
    try:
        return 0 <= time.time() - float(json.loads(STATE.read_text(encoding="utf-8"))["by_myself"]) < 180
    except (OSError, ValueError, KeyError, TypeError):
        return False


def left() -> float:
    """Seconds a guard from before a restart still has to run (0 = none)."""
    try:
        return max(0.0, float(json.loads(STATE.read_text(encoding="utf-8"))["until"]) - time.time())
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0


def stand(ctx, hud, live, seconds: float, stop: threading.Event, someone_else, jpg, loudly, settle: bool = True, hushed=lambda: False) -> list[str]:
    """The guard itself, until `stop` or the time is up. Returns when and why he rang (or, on a quiet guard, what he noticed).
    hushed: asked each time, so "no noise" said in the middle of the night counts at once."""
    import ctypes

    import psutil

    from .hud import winutil
    awake = ctypes.windll.kernel32.SetThreadExecutionState
    signs, end, came = Signs(time.time()), time.time() + seconds, []
    if not settle:
        signs.quiet_until = time.time() + 3
    told = shots = 0                                               # quiet: how much of it the owner has heard, and the pictures since
    alone, back, spoke = time.time(), 0, getattr(hud, "owner_spoke", 0) if hud is not None else 0
    remember(end, hushed())
    try:
        while not stop.wait(0.5) and time.time() < end:
            awake(0x80000001)                                      # the laptop stays awake as long as this thread guards
            now = time.time()
            fresh = live.running and live.history and now - live.history[-1][0] < 3
            faces = live.faces if fresh else []
            quiet = hushed()
            if len(came) > told:                                   # the owner is back when I see their face for a while, or hear their voice
                here = any(d["name"] == "owner" for d in faces)
                back = back + 1 if here else 0
                heard = getattr(hud, "owner_spoke", 0) if hud is not None else 0
                if quiet and (back >= 8 and now - alone > 60 or heard > spoke):
                    _tell_owner(ctx, hud, came[told:], shots)
                    told, shots, back = len(came), 0, 0
                    signs.quiet_until = now + 60
                spoke = max(spoke, heard)
            battery = psutil.sensors_battery()
            working = hud is not None and hud.busy                 # my own clicks are nobody's touch
            what, why = signs.look(now, stranger=bool(faces) and someone_else(faces), owner=any(d["name"] == "owner" for d in faces),
                                   picture=small(live.latest) if fresh else None, touched=winutil.idle_seconds() < 0.8 and not working,
                                   plugged=battery.power_plugged if battery else None)
            if not what:
                continue
            at = f"{datetime.datetime.now():%H:%M}"
            log.info("guard: %s%s (%s)", what, ", quietly" if quiet else "", why)
            if quiet:
                if fresh and shots < 60:
                    _take(jpg, live.latest)
                    shots += 1
                came.append(f"{at} ({why})")
                ctx.memory.add_message("assistant", f"[guard] Noticed quietly at {at}: {why}.")
                alone = signs.warned = now
                signs.quiet_until = now + (6 if len(came) < 20 else 60)
                continue
            if what == "warn":
                if hud is not None:
                    loudly(lambda: hud.speaker.say("I can see you. Please step away from this laptop, or I will sound the alarm."))
                signs.quiet_until = time.time() + 5
                continue
            came.append(f"{at} ({why})")
            if fresh:
                _take(jpg, live.latest)
            ctx.memory.add_message("assistant", f"[guard] The alarm rang at {at}: {why}.")
            if hud is not None:
                hud.emit(type="reply", text=f"I rang the alarm at {at}: {why}." + (" I kept one picture on this laptop (data/captures/guard_latest.jpg)." if fresh else ""))
                loudly(lambda: hud._ring(f"Step away from this laptop! Wake up, wake up! It's {at}, and {why}.", sound=siren(), seconds=90, first=6.0))
            yours = hud is not None and time.time() - getattr(hud, "owner_spoke", 0) < 100
            signs.quiet_until = time.time() + (120 if yours else 12)        # then he is on guard again: silencing it is not the end
            signs.warned, told = time.time(), len(came)
    finally:
        awake(0x80000000)
    remember(None)
    return came
