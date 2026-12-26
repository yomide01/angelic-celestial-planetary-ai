"""Everyday orders that a model kept getting wrong, done directly (instant.py asks here first).

Each one comes from a real evening with the owner (25 December 2026): "close all browsers" reopened a report, "show me the picture of the person"
offered to take a new one, "do you still remember to wake me" took four turns, "my name is not Angelic" was answered with "Angelic, ...".
"""
from __future__ import annotations

import datetime
import re
import sys
import time
from pathlib import Path

LEAD = (r"^\W*(?:(?:hey|hi|ok(?:ay)?|please|abeg|oya|now|so|and|but|well|no|not (?:mine|me|that)|angelic|sir|can you|could you|will you|i want you to|i need you to|first of all|"
        r"i said|i mean|i meant|just|quickly|kindly|help me)\b\W*)*")
END = r"(?:\W+(?:please|angelic|now|right now|for me|abeg|again|sir|thanks?|thank you|tho|though|sha|o+))*\W*$"
_AND_MORE = re.compile(r"\b(?:and|then)\s+(?:then\s+)?(?:save|send|e?mail|open|copy|put|write|create|make|remind|set|show|tell|search|play|start|go|read)\b|\b(?:except|but not|apart from|only)\b", re.I)
TIME = r"(?P<t>\d{1,2}(?:\s?[:.]\s?\d{2})?\s*(?:a\.?\s?m\b\.?|p\.?\s?m\b\.?|o'?clock)?|noon|midnight)"

BROWSERS = {"msedge": "Edge", "chrome": "Chrome", "firefox": "Firefox", "brave": "Brave", "opera": "Opera", "vivaldi": "Vivaldi"}
_BROWSERS = re.compile(LEAD + r"(?:close|quit|exit|shut|kill|end|stop)(?: down)? (?:all|every|any)(?: of)?(?: (?:the|my|your|open|running|web|internet))* browsers?\b.{0,110}$", re.I)
_WHO = r"(?:person|guard|intruder|stranger|thief|somebody|someone|some one|whoever|who (?:came|was)|the one who|that came|he|she)"
_PICTURE = re.compile(LEAD + r"(?=.*\b(?:picture|photo|image|pic|snapshot|capture)s?\b)(?=.*\b" + _WHO + r"\b)(?=.*\b(?:pull|show|open|bring|display|let me see|see|view|look at|where is|where'?s)\b).{8,170}$", re.I | re.S)
_TAKE = re.compile(r"\b(?:take|snap|shoot|capture) (?:a|an|another|one|my|me|his|her|their)\b|\bof (?:me|my ?self|us)\b", re.I)
_ELSEWHERE = re.compile(r"\b(?:google|online|internet|web|website|wikipedia|facebook|instagram|whats ?app|gallery|of a (?:person|stranger|thief|guard))\b", re.I)
_STOP_ALARM = re.compile(LEAD + r"(?:stop|end|silence|cancel|turn off|switch off|off|shut) (?:the |that |this |your )?(?:alarm|siren|noise|ringing|sound)" + END, re.I)
_BACK = re.compile(LEAD + r"(?:i'?m|i am|am) (?:back|awake|up|here|home)(?: now| already)?" + END, re.I)
_WAKE_ASK = re.compile(r"\b(?:do|did|will|would|have|are|can) you\b.{0,40}\b(?:remem?b\w*|forg[eo]t\w*|set|still|going to)\b.{0,40}\bwake me(?: up)?\b.{0,20}?\b" + TIME, re.I)
_WAKE = re.compile(r"\bwake me(?: up)?(?: (?:at|by|around|when it'?s|once it'?s))? " + TIME + r"|\b(?:once|when|if|at|by)(?: (?:it'?s|its|it is|the time is))? " + TIME.replace("?P<t>", "?P<t2>") + r"\W{1,4}(?:then |please )?wake me\b", re.I)
_NOT_MY_NAME = re.compile(r"\bmy name (?:is ?n[o']?t|is not|isn'?t|is never) (?:nol |a )?angelic\b|\bi(?:'m| am) not angelic\b|\bwhy (?:do|did|are|were) you (?:always |keep |still )?(?:on )?call(?:ing)? me angelic\b|"
                          r"\b(?:stop|don'?t) call(?:ing)? me angelic\b", re.I)
_HOT = re.compile(LEAD + r"why(?:'s| is| does)? (?:the |my |this )?(?:laptop|computer|pc|system|machine)(?: (?:so|very|too|getting|always|feel|feeling|running))* (?:hot|warm|heat(?:ing)?(?: up)?|overheat(?:ing)?)\b.{0,24}$", re.I)
_LISTEN = re.compile(LEAD + r"(?:(?:start|resume|begin|continue) listening(?: to (?:me|us|my voice))?|listen to (?:me|us|my voice|our voices?)(?= (?:again|back|now)\b)|(?:turn|switch) (?:on your ears|your ears (?:back )?on))(?: back)?" + END, re.I)
_DOWNLOADS = re.compile(LEAD + r"(?:(?:which|what)(?: (?:files?|things?|ones?))? (?:did|have) i (?:just |last |recently )?download(?:ed)?(?: (?:last|recently|lately))?|(?:show me |tell me |what(?:'s| is| are|'re) )?my (?:last|latest|newest|most recent|recent) downloads?(?: files?)?)" + END, re.I)
_ANYWAY = re.compile(LEAD + r"(?:yes\W+)?(?:close|quit|exit|shut down|go)(?: yourself| down)? (?:anyway|any way|regardless)" + END + "|" + LEAD + r"yes(?:\W+(?:close|quit|exit)(?: yourself)?)?" + END, re.I)
WARNED = 180                    # seconds in which "close anyway" answers my question


def _eyes():
    return sys.modules.get("angelic.tools.eyes")


def _guarding() -> bool:
    eyes = _eyes()
    return bool(eyes and eyes._watch.get("guard"))


def _clock(t: str) -> str:
    """"12 : 20 a.m." -> "12:20 am"."""
    t = re.sub(r"\s*[:.]\s*(?=\d)", ":", t.strip().lower())
    return re.sub(r"\s*([ap])\.?\s?m\b\.?", r" \1m", t)


def wake_time(text: str) -> datetime.datetime | None:
    """The moment in "once it's 12:20 am, wake me up" / "wake me up by 6"."""
    from .core import when
    m = _WAKE.search(text or "")
    t = m and (m["t"] or m["t2"])
    if not t:
        return None
    try:
        return when.parse(_clock(t))
    except ValueError:
        return None


# ── doing them ──
def _close_browsers(run, m):
    from .browser_pane import current_browser
    from .tools.apps import running
    closed, open_ = [], []
    for exe, name in BROWSERS.items():
        if running(exe):
            out = run("close_app", {"name": exe})
            (closed if out.startswith(("Closed", "Forced")) else open_).append(name)
    mine = current_browser()
    if mine is not None:
        mine.hide()
    said = f"Closed {' and '.join(closed)}." if closed else "None of your browsers was open." if not open_ else ""
    if open_:
        said += f" {' and '.join(open_)} is still open: it may be asking about something unsaved."
    return (said + (" My own browser window is closed too." if mine is not None else " My own browser isn't running either.")).strip()


def _guard_picture(run, m):
    from .config import DATA
    pic = DATA / "captures" / "guard_latest.jpg"
    if not pic.exists():
        return "I have no such picture: nobody came near while I was on guard and my camera could see."
    out = run("open_target", {"target": str(pic)})
    if not re.match(r"Opened|.* was already open", out):
        return None
    at = datetime.datetime.fromtimestamp(pic.stat().st_mtime)
    day = "today" if at.date() == datetime.date.today() else f"on {at:%A %d %B}"
    from . import guard
    more = len([p for p in guard.pictures() if pic.stat().st_mtime - p.stat().st_mtime < 12 * 3600])
    return f"Here is the picture I took on guard, {day} at {at:%H:%M}." + (f" There are {more} from that time in my guard folder." if more > 1 else "")


def _end_guard(run, m):
    eyes = _eyes()
    return "Welcome back. I've stopped guarding; here is what happened." if eyes and eyes.stop_watch() else None


def _wake_again(run, m):
    """"Do you still remember to wake me at 12:20?": looked up, and set at once when it isn't there."""
    from .core import when
    try:
        due = when.parse(_clock(_WAKE_ASK.search(run.text)["t"]))
    except ValueError:
        return None
    clock = run.ctx.extra.get("scheduler")
    for x in clock.pending() if clock else []:
        if abs(float(x["due"]) - due.timestamp()) < 90:
            return f"Yes. I'll wake you {when.say_time(due)}."
    return set_wake(run, due, "It wasn't set, my apologies. It is now: I'll wake you {}.")


def set_wake(run, due: datetime.datetime, words: str = "I'll wake you {}.") -> str | None:
    from .core import when
    out = run("reminder", {"action": "add", "kind": "alarm", "when": f"{due:%Y-%m-%d %H:%M}", "text": "Time to wake up"})
    return words.format(when.say_time(due)) if out.startswith("Set:") else None


def _name(run, m):
    hud = run.ctx.extra.get("hud")
    user = getattr(hud, "user", "") or str((run.ctx.cfg.get("assistant") or {}).get("user_name") or "")
    return f"You're right, and I'm sorry. Angelic is my name{f'; yours is {user}' if user else ', not yours'}. I won't mix them up again."


def _listen(run, m):
    out = run("listening", {"on": True})
    return None if out.startswith("Error") else "I'm listening again."


def _downloads(run, m):
    base = Path.home() / "Downloads"
    try:
        files = sorted((p for p in base.iterdir() if p.is_file() and not p.name.lower().endswith((".ini", ".crdownload", ".tmp", ".part"))), key=lambda p: p.stat().st_ctime, reverse=True)[:3]
    except OSError:
        return None
    if not files:
        return "Your Downloads folder has no files in it."

    def when(p):
        d = datetime.datetime.fromtimestamp(p.stat().st_ctime)
        return f"today at {d:%H:%M}" if d.date() == datetime.date.today() else f"{d:%d %B at %H:%M}"
    return f"The last one is {files[0].name}, {when(files[0])}." + (" Before that: " + " and ".join(f"{p.name} ({when(p)})" for p in files[1:]) + "." if len(files) > 1 else "")


def _quit_now(run, m):
    run.ctx.extra.pop("quit_warned", None)
    return run("self_control", {"action": "quit"})


def before_quit(ctx) -> str | None:
    """Closed, he can't ring: an alarm in the next hours is worth one question. The second time he simply goes."""
    clock, now = ctx.extra.get("scheduler"), time.time()
    if clock is None or now - ctx.extra.get("quit_warned", 0) < WARNED:
        return None
    soon = [x for x in clock.pending() if x["kind"] in ("alarm", "reminder", "timer") and 0 < float(x["due"]) - now < 14 * 3600]
    if not soon:
        return None
    ctx.extra["quit_warned"] = now
    first = min(soon, key=lambda x: float(x["due"]))
    from .core import when
    return (f"One thing first: your {first['kind']} {when.say_time(datetime.datetime.fromtimestamp(float(first['due'])))} can't ring while I'm closed. "
            "Say \"close anyway\", or leave me running and I'll stay quiet until then.")


_quit_ctx: dict = {}


def wanted(text: str):
    """The function for this order, or None."""
    t = re.sub(r"\s+", " ", text or "").strip()
    if not t or len(t) > 220:
        return None
    if time.time() - _quit_ctx.get("at", 0) < WARNED and _ANYWAY.match(t):
        return _quit_now
    if _NOT_MY_NAME.search(t):
        return _name
    if _BROWSERS.match(t) and not _AND_MORE.search(t):
        return _close_browsers
    if _PICTURE.match(t) and not _ELSEWHERE.search(t) and not _AND_MORE.search(t) and not _TAKE.search(t.replace("you took", "")):
        return _guard_picture
    if _guarding() and (_STOP_ALARM.match(t) or _BACK.match(t)):
        return _end_guard
    if _WAKE_ASK.search(t):
        return _wake_again
    for pat, fn in ((_LISTEN, _listen), (_DOWNLOADS, _downloads)):
        if pat.match(t):
            return fn
    if _HOT.match(t):
        from .instant import _cooling
        return _cooling("get")
    return None
