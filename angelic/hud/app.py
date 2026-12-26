"""Angelic Celestial Planetary AI on screen: a small see-through glowing dot that listens for "Angelic ...".

- Say "Angelic, <request>" any time: no clicking needed. Angelic answers out loud; the dot glows while it works.
- Click the dot (or press Ctrl+Alt+J) to open a small panel and type instead.
- While Angelic works on the screen, apps or the browser, it hides itself so it isn't in the way.
Run with:  .venv\\Scripts\\pythonw.exe -m angelic.hud
"""
from __future__ import annotations

import ctypes
import datetime
import hmac
import json
import logging
import os
import queue
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import uuid
import urllib.parse
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .. import naming
from ..config import DATA, ROOT, SKILLS, load_config

WEB = Path(__file__).parent / "web"
DOT_TITLE, PANEL_TITLE = "Angelic Celestial Planetary AI", "Angelic Celestial Planetary AI Panel"
DOT = 56                       # the face when idle: a small, faint orb (px)
FACE_BIG = 210                 # the full face while Angelic listens, thinks or speaks (px)
ACTIVE = ("listening", "thinking", "speaking", "asking")
PANEL_W, PANEL_H = 430, 620     # the chat on its own, until you drag it to another size
CHAT_MIN = (340, 380)
DOCK_DEFAULT, DOCK_MIN = (1000, 600), (700, 420)   # the panel while Angelic's browser is inside it
CODE_DEFAULT, CODE_MIN = (1180, 690), (420, 420)   # the panel while the Code view is open
PORT = 47391
STATE_FILE = DATA / "hud_state.json"
GREY = (240, 240, 240)
log = logging.getLogger("angelic.hud")

TOOL_LABELS = {
    "laptop_info": "Checking the laptop", "list_folder": "Looking through files", "read_file": "Reading a file",
    "find_files": "Searching files", "write_file": "Writing a file", "move_path": "Moving files",
    "delete_path": "Deleting", "copy_path": "Copying files", "zip_files": "Working with a zip",
    "scan_folder": "Going through the folder", "run_powershell": "Running a command",
    "web_search": "Searching the web", "read_webpage": "Reading a web page", "browser": "Browsing",
    "look_at_screen": "Looking at the screen", "computer": "Using the computer", "show_where": "Showing you where", "live_mode": "Live mode", "eyes": "Looking",
    "remember": "Remembering", "recall": "Checking memory", "forget": "Forgetting", "lesson": "Learning",
    "self_status": "Checking myself", "create_skill": "Building a new skill", "github_skills": "Looking at skills", "use_skill": "Using a skill", "open_target": "Opening",
    "power": "Power", "updates": "Updates", "pc_settings": "Changing a setting", "clipboard": "Using the clipboard",
    "take_screenshot": "Taking a screenshot", "set_wallpaper": "Changing the wallpaper",
    "make_document": "Writing a document", "windows": "Arranging windows", "ui_tree": "Reading the app",
    "ui_act": "Working in the app", "reminder": "Setting a reminder",
    "battery_alert": "Battery alerts", "processes": "Checking running programs", "google": "Using Google",
    "market": "Checking the market", "trade_execute": "Preparing an order", "sing": "Singing",
    "play_music": "Finding the music", "plan": "Planning", "step": "Next step", "use_tools": "Getting the right tools",
    "ask_user": "Asking you", "code_project": "Setting up the project", "code_run": "Running the code",
    "code_agent": "Coding", "subagents": "Putting my team on it", "windows_skills": "Working in Windows", "video": "Working on the video", "blender": "Working in 3D", "code_check": "Testing the code", "code_look": "Reading the code", "code_git": "Working with git",
    "edit_file": "Editing a file",
    "install": "Installing", "listening": "Adjusting my ears",
    "learn_my_voice": "Learning your voice", "guest_voice": "Learning a voice",
}
# Angelic steps out of the way only when it needs a clean look at your screen. Its browser lives inside the chat
# panel, and opening/closing apps leaves the orb where it is.
HIDE_TOOLS = {"look_at_screen", "take_screenshot", "computer", "show_where"}
# Mid-task, one or two stray words picked up by the microphone aren't a correction unless they sound like one.
CORRECTS = re.compile(r"\b(no|not|don'?t|wrong|instead|actually|rather|meant|mean|change|make|use|also|and|add|skip|"
                      r"undo|again|faster|slower|bigger|smaller|other|different|open|close|play|try|angelic|stop|cancel|"
                      r"delete|remove|save|send|write|put|show|turn|start|restart)\b", re.I)
YES = re.compile(r"\b(yes|yeah|yep|yup|sure|ok|okay|go ahead|do it|allow|confirm|proceed|affirmative|correct|"
                 r"please do|oya|do am|of course|absolutely|definitely|(?:send|delete|pay|post|run) (?:it|am|them))\b", re.I)
NO = re.compile(r"\b(no|nope|nah|don'?t|do not|stop|cancel|deny|never|wait|not|leave (?:it|am|that)|later|forget|hold on|"
                r"hang on|abort|refuse|reject|wrong|unsure|(?:is|must|should|can|wo|did)n'?t|cannot)\b", re.I)
_NOT_A_NO = re.compile(r"\b(no (?:problem|wahala|worries|issues?|doubt)|why not|not a problem|(?:don'?t|do not|never) "
                       r"(?:worry|wait|mind(?: me)?|ask(?: me)?(?: this| that)?(?: again)?))\b", re.I)


def yes_or_no(text: str) -> bool | None:
    """The answer to "may I ...?". Any doubt is a no ("I'm not sure"); chatter and questions are neither (None)."""
    t = text.replace("\u2019", "'").strip()
    t = _NOT_A_NO.sub(" ", t)          # "yes, don't ask me again" is a yes
    if NO.search(t):
        return False
    m = YES.search(t)
    if not m or t.endswith("?") or re.match(r"\W*(?:are|is|what|why|which|how|who|when|where)\b", t, re.I):
        return None
    return True if len(t.split()) <= 8 or not t[:m.start()].strip(" ,.!") and m.group(0).lower() not in ("ok", "okay", "sure") else None


# Handled at once, without asking a brain (so they work even when every AI service is busy):
# (each one must be the WHOLE request: "why did you stop listening to me?" and "enable mic in Zoom" are for a brain)
_LEAD = (r"^\W*(?:(?:angelic|ok(?:ay)?|hey|oh|um+|uh+|please|pls|plz|abeg|biko|oya|just|alright|right|well|so|sorry|now|kindly|"
         r"can you|could you|i said|you can|you may|you should|i want you to|i need you to|bro)\W+)*")
_SOFT = (r"it|that|this|now|please|pls|abeg|angelic|o+|jare|joor|sha|sir|right now|at once|immediately|first|for now|"
         r"thanks|thank you|again|already")
_TAIL = rf"\W*(?:(?:{_SOFT})\b\W*)*$"
_WHY = rf"(?:{_TAIL}|(?:\W+(?:{_SOFT}))*\W+(?:because|cos|until|till|while|for|when|i|i'm|i am|let me|someone|there)\b[^.;]*$)"
_PLEASE = r"\W*(?:(?:angelic|please|okay|ok|hey|can you|i want you to|you should|from now on)\W+)*"
TYPED_QUIET = re.compile(_PLEASE + r"(?:(?:don'?t|do not|never|stop) (?:speak|talk|speaking|talking|say anything|read)(?: (?:out loud|aloud|it|your (?:answers?|replies)))* when i(?:'m| am)? typ(?:e|ing)|only (?:speak|talk)(?: to me)? when i (?:speak|talk)(?: to you)?|"
                         r"(?:only )?(?:answer|reply)(?: me)?(?: only)? (?:in (?:text|writing)|with text)(?: only)?(?: when i type)?)\W*", re.I)
TYPED_ALOUD = re.compile(_PLEASE + r"(?:(?:always )?(?:speak|talk|answer aloud|reply aloud|say your (?:answers?|replies))(?: (?:out loud|aloud|to me|back))* (?:(?:even |also )?when i(?:'m| am)? typ(?:e|ing))|always (?:speak|talk|answer aloud|say your (?:answers?|replies)|talk back)(?: (?:out loud|aloud|to me|back))*|"
                         r"(?:speak|say|read)(?: out)? your (?:answers?|replies)(?: (?:out loud|aloud|to me))*)\W*", re.I)
EARS_OFF = re.compile(_LEAD + r"(?:(?:stop|quit|no more|cease) (?:listening|hearing)(?: (?:to )?(?:me|us|my voice))?|"
                      r"(?:don'?t|do not) (?:keep )?(?:listen|hear)(?:ing)?(?: (?:to )?(?:me|us|my voice))?|"
                      r"(?:mute|turn off|switch off|disable|close|off) (?:your |ur )?(?:own )?(?:ears|mic(?:rophone)?|listening)|"
                      r"(?:turn|switch) (?:your |ur )(?:ears|mic(?:rophone)?|listening) off|go deaf)(?! to\b)" + _WHY, re.I)
EARS_ON = re.compile(_LEAD + r"(?:(?:start|resume|begin) listening(?: (?:to|for) (?:me|us|my voice))?|listen to (?:me|my voice) again|"
                     r"(?:turn|switch) (?:back )?on (?:your |ur )?(?:ears|listening)|(?:turn|switch) (?:back )?on (?:your |ur )mic(?:rophone)?|"
                     r"(?:turn|switch) (?:your |ur )(?:ears|mic(?:rophone)?|listening) (?:back )?on|"
                     r"(?:unmute|enable|open) (?:your |ur )?(?:ears|mic(?:rophone)?|listening))(?! to\b)" + _WHY, re.I)
# Secrets are never passed on: not to the AI services, not to memory, not to the log.
SECRET = re.compile(r"\b(?:pass ?word|passcode|pass code|pin code|pin number|my pin|pwd|cvv|cvc|otp|one[- ]time (?:code|password)|"
                    r"card number|security code|verification code)\b", re.I)
_NOT_A_VALUE = re.compile(r"(?:not|no|wrong|right|correct|incorrect|invalid|valid|missing|empty|required|optional|too|the|an?|in|on|at|for|from|with|when|"
                          r"what|that|this|it|saved|set|weak|strong|short|long|asked|needed|expired|gone|lost|forgotten|hidden|shown|accepted|"
                          r"rejected|checked|done|fine|ok(?:ay)?|here|there|never|always|also|still|only|being|by|to|and|or|if|"
                          r"min(?:imum)?|max(?:imum)?|least|between|more|less|stored|hashed|encrypted|masked|sent|entered|typed|visible|changed|"
                          r"reset|blank|same|different|unique|used|mandatory|must|should|working|showing|coming|loading|failing|asking|giving|"
                          r"refusing|disappearing|appearing|overlapping|now|just|very|so|really|already|case[- ]sensitive|plain|numeric|text|"
                          r"string|varchar\S*|str|null|none|true|false|undefined|something|anything|one|my|your|his|her|their|new|old)", re.I)
# "password field", "card number box": the thing on a page, not a secret
_ABOUT_ONE = re.compile(r"\W*(?:[\w']+ )?(?:fields?|box(?:es)?|managers?|resets?|pages?|forms?|screens?|inputs?|strength|hints?|checkers?|generators?|"
                        r"labels?|buttons?|columns?|e?mails?|links?|polic(?:y|ies)|rules?|validation|protected|length|expiry|settings?|"
                        r"error|messages?|prompts?|placeholders?|section|list|security|requirements?|format)\b", re.I)
_TEST_CARDS = re.compile(r"4242(?:[ -]?4242){3}|4084[ -]?0840[ -]?8408[ -]?4081")      # Stripe's and Paystack's, printed in their guides


def tells_secret(text: str) -> bool:
    """Is a real password or code being given ("my password is ...", "the otp 482913")? Just talking about one
    ("the checkout accepts abc as a card number") is an ordinary request."""
    text = _TEST_CARDS.sub("a test card", text)
    for m in SECRET.finditer(text):
        after, kind = text[m.end():m.end() + 80], m.group(0).lower()
        mine = re.search(r"\b(?:my|our|the real)\s+(?:[\w']+\s+){0,3}$", text[:m.start()], re.I) or kind == "my pin"
        thing = _ABOUT_ONE.match(after)
        digits = re.match(r"\W{0,3}(?:\w+\W+){0,2}?((?:\d[ -]?){3,19})\b", after)
        n = len(re.sub(r"\D", "", digits.group(1))) if digits else 0
        if kind == "card number":               # always a long number: "card number 1234 should show an error" is a test
            v = re.match(r"[^.?!\n]{0,25}?((?:\d[ -]?){4,19})", after)
            if v and (mine or len(re.sub(r"\D", "", v.group(1))) >= 12):
                return True
            continue
        v = re.match(r"[^.?!\n]{0,25}?(?:\b(?:is|was|na)\b|=|:)\s*[\"'`]?(\S{3,})", after, re.I)
        if v:
            word = v.group(1).strip("\"'`,.;:!?)(")
            mixed = bool(re.search(r"\d", word)) and not re.fullmatch(r"\d+[-+]\d*|(?:19|20)\d\d", word)
            if mixed and not (thing and not mine) or not (thing or _NOT_A_VALUE.fullmatch(word)):
                return True
        phone = digits and re.match(r"\W*(?:to|from|on|for|at)\W+(?:\+?234|0)[\d -]{9,}", after, re.I)
        year = digits and n == 4 and re.fullmatch(r"(?:19|20)\d\d\W*", digits.group(1)) and thing
        if n >= (3 if kind in ("cvv", "cvc", "security code") else 4) and not (phone or year or thing and not mine):
            return True
        # "log in with ayo@x.com and password Blue42sky", "change my password to Blue42sky"
        v = re.match(r"\W{1,3}(?:to\s+[\"'`]?)?(?=\S*\d)(?=\S*[a-z])(\S{6,})", after, re.I)
        if v and not re.match(r"sha-?\d|md5|base64|argon2|bcrypt|pbkdf2|oauth2|utf|\d+-?(?:char|digit|step|factor)|\S+\.\w{2,4}\b",
                              v.group(1), re.I):
            return True
        v = re.match(r"\s+to\s+[\"'`]?([^\s\"'`.,!?]{4,})[\"'`]?\W*(?:please|abeg)?\W*$", after, re.I)
        if v and not _NOT_A_VALUE.fullmatch(v.group(1)) and not re.match(r"(?:login|passcode|hidden|strong\w*)$", v.group(1), re.I) and \
                re.search(r"\b(?:change|set|reset|make|update)\s+(?:my|the|our)\s+(?:[\w-]+\s+){0,2}$", text[:m.start()], re.I):
            return True
    return False


CLOSE_MY_BROWSER = re.compile(  # Angelic's OWN browser ("your browser" from where you stand)
    r"^\W*(?:(?:please|angelic|ok(?:ay)?|now|can you|could you|go ahead and)\W+)*"
    r"(?:close|hide|shut(?: down)?|put away|exit|dismiss|minimi[sz]e)\s+"
    r"(?:(?:your|ur|angelic'?s|the angelic|the)\s+(?:own\s+)?browser\s+(?:pane|window|panel)|"
    r"(?:your|ur|angelic'?s|your own)\s+browser)(?:\s+(?:pane|window|panel|please|now|angelic))*\W*$", re.I)
_UNIT = r"(?:sec(?:ond)?s?|moment|minutes?|mins?|bit)"
WAIT_NOW = re.compile(_LEAD.replace("angelic|", "angelic|no|", 1) + rf"(?:wait|hold (?:on|it|up)|hang on|pause|one {_UNIT}|just a {_UNIT}|"
                      rf"give me (?:a|one|some|two|a few) (?:{_UNIT}|time))\W*(?:(?:for me|(?:a|one|small|little|a little|a few) ?{_UNIT}?|"
                      rf"(?:the |your |this )?(?:task|job|work)|{_SOFT})\b\W*)*$", re.I)
GO_ON = re.compile(r"^\W*(?:(?:angelic|ok(?:ay)?|alright|right|yes|yeah|oya|please|abeg|now|you (?:can|may|fit|should))\W+)*(?:go on|carry on|"
                   r"continue|resume|keep going|go ahead|proceed|unpause|let'?s (?:go|continue)|i'?m (?:back|ready)|yes|yeah|ok(?:ay)?|"
                   rf"alright|oya)\W*(?:(?:with|the|your|task|job|work|na|working|{_SOFT})\b\W*)*$", re.I)
STOP_NOW = re.compile(_LEAD.replace("angelic|", "angelic|no|wait|", 1) + r"(?:(?:stop|cancel|abort|halt)(?:\W+(?:stop|cancel))*"
                      r"(?: (?:talking|singing|speaking|rapping|reading|working|(?:doing )?what you(?:'re| are) doing|"
                      r"doing (?:it|that|this)|(?:the|this|that|your|my) (?:(?:current|whole) )?(?:task|job|work|request)))?|"
                      r"never ?mind|forget (?:about )?(?:it|that)|leave (?:it|that|am)(?: alone)?|(?:that|it)'?s enough|enough|shut up|"
                      r"don'?t (?:bother|do (?:it|that|am)))"
                      rf"\W*(?:(?:everything|all|am|wait|{_SOFT})\b\W*)*$", re.I)
# mid-task: asking how it goes, or a kind word. The work carries on.
HOW_FAR = re.compile(_LEAD + r"(?:how far(?: (?:have you gone|with .{1,40}))?|(?:are you|you) (?:done|finished|still (?:working|there|on it)|there)|"
                     r"(?:have you|you don|you've) (?:finish(?:ed)?|done it)|is it (?:done|ready|finished)|(?:any|what'?s the|what is the) "
                     r"(?:progress|status|update)|progress|status|what(?:'s| is) (?:happening|going on)|what are you doing|how(?:'s| is) it "
                     r"(?:going|coming(?: along)?))(?:\W+(?:yet|so far|now|angelic|abeg|please|o+))*\W*$", re.I)
KIND_WORD = re.compile(r"^\W*(?:(?:angelic|ok(?:ay)?|oh|alright)\W+)*(?:thanks?(?: you)?|good(?: job| work)?|nice(?: one| work)?|great|cool|ok(?:ay)?|"
                       r"alright|well ?done|perfect|you do well|take your time|no (?:problem|wahala|rush|worries)|hmm+|lol|wow)"
                       r"\W*(?:(?:angelic|so much|very much|bro|sir|o+|thanks|thank you)\b\W*)*$", re.I)
def end_for_sure(seconds: float) -> bool:
    """Windows itself ends this process after so long, without any Python: a thread that is stuck in Windows while it holds Python's lock stops
    every other thread too, a Timer included (that happened: he stayed half closed and nothing could start him again)."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateTimerQueueTimer.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.ULONG]
    # the timer calls TerminateProcess(this process, 1) directly: the two take the same kind of arguments
    return bool(k.CreateTimerQueueTimer(ctypes.byref(wintypes.HANDLE()), None, ctypes.cast(k.TerminateProcess, ctypes.c_void_p), ctypes.c_void_p(-1), int(seconds * 1000), 0, 0))


ALARM_OFF = re.compile(_LEAD + r"(?:(?:turn|switch|shut|off)\s+(?:it|that|(?:the|my) (?:alarm|timer))\s+off|off (?:it|the (?:alarm|timer))|"
                       r"(?:stop|pause|silence|dismiss|cancel|end|turn off|switch off|mute)\s+(?:the |that |my |this )?(?:it|alarm|timer|ringing|noise|sound)|"
                       r"i'?m (?:up|awake)|i (?:have |don |'ve )?(?:woken up|wake(?: up)?|heard(?: you| it)?|hear)|ok(?:ay)?|thanks?(?: you)?|got it|"
                       rf"alright|yes|quiet|be quiet)\W*(?:(?:{_SOFT})\b\W*)*$", re.I)
_SPAN = r"(?:\d+|an?|one|two|three|five|ten|fifteen|twenty|thirty|half an) ?(?:more )?(?:s|secs?|seconds?|m|mins?|minutes?|h|hrs?|hours?)"
# "remind me in 10 minutes to call mum" is a new reminder, not a snooze
SNOOZE = re.compile(_LEAD + rf"(?:snooze(?: (?:it|that|am|the alarm))?(?: (?:for|till|until|in|another|by)\b[\w :.]{{1,30}}| {_SPAN})?|(?:give me )?{_SPAN}|"
                    rf"remind me (?:again )?(?:in {_SPAN}|later)|remind me again)\W*(?:(?:{_SOFT})\b\W*)*$", re.I)


def safe_link(url) -> str:
    """A link from a reply or a web page, if it's one the browser may open: a web address or an email address, nothing else."""
    url = str(url or "").strip()
    if len(url) > 2000 or re.search(r"[\x00-\x20\x7f<>\"`\\^{}|]", url):
        return ""
    try:
        u = urllib.parse.urlsplit(url)
        if u.scheme.lower() in ("http", "https") and u.hostname and not u.username and not u.password:
            return url
        if u.scheme.lower() == "mailto" and re.fullmatch(r"[^@/?]+@[\w.-]+", urllib.parse.unquote(u.path)):
            return f"mailto:{u.path}"          # just the address: no ready-made text, no attachments
    except ValueError:
        pass
    return ""


def local_link(url) -> str:
    """The same for the code preview: only a site running on this laptop."""
    url = safe_link(url)
    host = (urllib.parse.urlsplit(url).hostname or "").lower() if url else ""
    return url if host in ("localhost", "127.0.0.1", "::1") else ""


class DotBridge:
    """Minimal JS bridge for the floating orb (dot.html): never exposes coding, keys, or permissions."""

    def __init__(self, hud: "Hud"):
        self._hud = hud

    def ready(self):
        return self._hud.info()

    def toggle_panel(self):
        self._hud.toggle_panel()
        return True


def _finite(v, lo: float = -10000.0, hi: float = 10000.0) -> float:
    import math
    x = float(v)
    if not math.isfinite(x):
        raise ValueError("non-finite number")
    return max(lo, min(hi, x))


class Bridge:
    """Functions the dot and panel (JavaScript) can call."""

    def __init__(self, hud: "Hud"):
        self._hud = hud

    def ready(self):
        return self._hud.info()

    def ask(self, text):
        self._hud.submit(str(text)[:4000], voice=False)
        return True

    def listen(self):
        self._hud.start_listening()
        return True

    def cancel_listen(self):
        self._hud.cancel_listening()
        return True

    def stop(self):
        self._hud.stop()
        return True

    def toggle_panel(self):
        self._hud.toggle_panel()
        return True

    def hide_panel(self):
        self._hud.hide_panel()
        return True

    # the Code view (hud/workbench.py): a project is always a name in Documents\\Code, a path is always inside it
    def code_state(self):
        return self._hud.bench.state()

    def code_choose(self, project):
        return self._hud.bench.choose(project)

    def code_tree(self, project):
        return self._hud.bench.tree(project)

    def code_read(self, project, rel):
        return self._hud.bench.read(project, rel)

    def code_save(self, project, rel, text, known, encoding, eol, force):
        return self._hud.bench.save(project, rel, text, known, encoding, eol, force is True)

    def code_new(self, project, rel):
        return self._hud.bench.new_file(project, rel)

    def code_folder(self, project, rel):
        return self._hud.bench.new_folder(project, rel)

    def code_rename(self, project, rel, to):
        return self._hud.bench.rename(project, rel, to)

    def code_delete(self, project, rel):
        return self._hud.bench.delete(project, rel)

    def code_coder(self, who):
        out = self._hud.bench.coder(who)
        if out.get("ok"):
            self._hud._state_set("coder", who)
        return out

    def code_search(self, project, query, case, word):
        return self._hud.bench.search(project, query, bool(case), bool(word))

    def code_changes(self, project):
        return self._hud.bench.changes(project)

    def code_diff(self, project, rel, base):
        return self._hud.bench.diff(project, rel, "angelic" if base == "angelic" else "git")

    def code_commit(self, project, message):
        return self._hud.bench.commit(project, message)

    def code_problems(self, project, rel):
        return self._hud.bench.problems(project, rel)

    def code_run(self, project, command):
        return self._hud.bench.run(project, command)

    def code_stop(self, rid):
        return self._hud.bench.stop(rid)

    def code_vscode(self, project):
        return self._hud.open_in_vscode(project)

    def code_browse(self, url):
        return self._hud.preview_in_browser(url)

    def code_mode(self, on):
        threading.Thread(target=self._hud.set_code_mode, args=(bool(on),), daemon=True).start()
        return True

    def panel_resize(self, grow_w, grow_h):
        try:
            gw, gh = _finite(grow_w), _finite(grow_h)
        except (TypeError, ValueError):
            return False
        threading.Thread(target=self._hud.resize_panel, args=(gw, gh), daemon=True).start()
        return True

    def panel_max(self):
        threading.Thread(target=self._hud.toggle_max, daemon=True).start()
        return True

    def history(self):
        return self._hud.past_messages()

    def vitals(self):
        from .homescreen import vitals
        return vitals(self._hud)

    hide = hide_panel

    def answer_permission(self, pid, ok):
        self._hud.answer_permission(str(pid), bool(ok), "the panel")
        return True

    def dismiss_task(self, tid):
        self._hud.dismiss_task(int(tid))
        return True

    def save_keys(self, keys):
        return self._hud.save_keys(keys if isinstance(keys, dict) else {})

    def remove_key(self, env):
        return self._hud.save_keys({str(env): None})

    def open_url(self, url):
        url = safe_link(url)
        if url:
            webbrowser.open(url)
        return bool(url)

    # Angelic's browser inside the panel
    def dock_slot(self, x, y, w, h, inner_w):
        try:
            args = (_finite(x), _finite(y), _finite(w, 0, 10000), _finite(h, 0, 10000), _finite(inner_w, 1, 10000))
        except (TypeError, ValueError):
            return False
        threading.Thread(target=self._hud.set_dock_slot, args=args, daemon=True).start()
        return True

    def dock_resize(self, grow_w, grow_h):
        threading.Thread(target=self._hud.resize_dock, args=(float(grow_w), float(grow_h)), daemon=True).start()
        return True

    def dock_cycle(self):
        threading.Thread(target=self._hud.cycle_dock_size, daemon=True).start()
        return True

    def dock_pop(self):
        threading.Thread(target=self._hud.undock, args=("float",), daemon=True).start()
        return True

    def dock_close(self):
        threading.Thread(target=self._hud.undock, args=("close",), daemon=True).start()
        return True


class Hud:
    def __init__(self):
        from ..brains import BrainRouter, build_brains, build_reserves
        from ..memory import Memory
        from ..model_watch import ModelWatcher
        from ..tools import ToolContext
        from .listen import Listener
        from .speak import Speaker

        self.cfg = load_config()
        self.hcfg = self.cfg.setdefault("hud", {})
        a = self.cfg["assistant"]
        self.name = a.get("name") or "Angelic Celestial Planetary AI"
        self.short = naming.NAME
        a["user_name"] = self._state_get("called") or a.get("user_name") or ""
        self.user = a["user_name"]
        self.dot = self.panel = None
        from .homescreen import HomeScreen
        self.home = HomeScreen(self)                      # Angelic in place of the Windows desktop, when you ask for it
        self.hwnd_dot = self.hwnd_panel = 0
        self.dot_shown = False
        self.face_big = False
        self.centered = False                             # desktop clear / you're away: face in the middle
        self._face_mode = None
        self.face_anchor: tuple[int, int] | None = None   # bottom-right corner of the small face
        self._face_rect = None                            # where WE last put the face (to tell drags apart)
        self.user_busy = False                            # you're typing/clicking in another app
        self.apps_open = False                            # an app is open on your screen: he stays away (keeps_away)
        self.hcfg["only_when_curious"] = self._state_get("only_when_curious", self.hcfg.get("only_when_curious", True))
        self._told_slow = 0.0
        self.festive: dict | None = None                # what day it is, on a special one (festive.py)
        self.show_look, self.started = None, time.time()
        self.visit_until, self._was_active = 0.0, False   # ...except for a short visit
        self.quitting = False
        self._face_lock = threading.RLock()
        self.panel_open = False
        self._panel_gen = 0
        self.docked = False                               # Angelic's browser is showing inside the panel
        self.browser_floating = False                     # you popped it out into its own window
        self.dock_size = tuple(self._state_get("dock_size") or DOCK_DEFAULT)
        self.chat_size = tuple(self._state_get("chat_size") or (PANEL_W, PANEL_H))
        self.code_size = tuple(self._state_get("code_size") or CODE_DEFAULT)
        self.coding = False                               # the Code view is open in the panel
        self._before_max = None                           # the size to go back to after "maximise"
        self._tool_no = 0
        self._tools_open: dict[str, list[tuple[int, str]]] = {}      # actions that have started and not finished: name -> (number, detail)
        self._dock_lock = threading.RLock()
        self._slot = None                                 # where the browser area is inside the panel
        self.stealth = False
        self._panel_before_stealth = False
        self.fullscreen = False
        self.user_hid_dot = False
        self.state = "idle"
        self.busy = False
        self.locked = False
        self.locked_since = 0.0
        self.transparent = True
        self.hotkey_text = str(self.hcfg.get("hotkey", "ctrl+alt+j"))
        self.hotkey_ok = False
        self.tray = None
        self._jsq: queue.Queue = queue.Queue(maxsize=300)
        self._js_since = 0.0
        threading.Thread(target=self._js_pump, name="js", daemon=True).start()
        self._last_level = -1.0
        self.permissions: dict[str, dict] = {}
        self.voice_perm: str | None = None
        self.question: dict | None = None                  # a clarifying question waiting for your answer
        self.jobs: queue.Queue = queue.Queue()
        self.agent = None
        from .guests import Guests
        self.guests = Guests()                          # other voices you let me know, and the little they may do
        self._with_guest = False
        from .butler import Reporter
        self.butler = Reporter(self.say_progress, lambda: self.title)
        self._aside = threading.Lock()            # one voice at a time: a remark about the job, then the answer
        self._aloud_now = False
        self._keys_lock = threading.Lock()
        from .caption import Caption
        self.caption = Caption()
        self.memory = Memory(DATA / "memory.db")          # (the old open file, moved into the encrypted one the first time)
        self._know_names()
        self.memory.on_learn = lambda facts: log.info("learned %d fact(s) about you", len(facts))
        if self.memory.problem:
            log.warning("memory: %s", self.memory.problem)
        self.watcher = ModelWatcher(DATA, notify=self.notice)
        reserves = build_reserves(self.cfg) if self.cfg.get("reserve_helpers", True) else []
        self.router = BrainRouter(build_brains(self.cfg) + reserves, self.watcher, notify=self.notice)
        from ..local_ollama import build
        self.router.local = build(self.cfg)               # loaded only when it's needed
        self.ctx = ToolContext(cfg=self.cfg, memory=self.memory, router=self.router, watcher=self.watcher,
                               confirm=self.request_permission, notify=self.notice, on_tool=self.on_tool)
        self.ctx.extra["coder"] = {"junior": "angelic"}.get(self._state_get("coder"), self._state_get("coder")) or ""        # who writes the code, chosen in the Code view
        self.taskbar = None
        self.character = None                             # Angelic's own character, and the figure he can be (character.py)
        self.speaker = Speaker(self.cfg, on_level=self.level)
        self.singing = False                    # then only a word like "stop" or his name ends it, not talk in the room
        self.speaker.on_song = self._on_song
        self.speaker.polish = self.mannerly
        from .. import accent
        saved_gender = self._state_get("voice_gender") or self.hcfg.get("voice_gender") or "male"
        accent.use("female" if saved_gender == "female" else "male")
        self.speaker.offline_voice = accent.WINDOWS
        self.speaker.set_voice(accent.VOICES[self._state_get("accent") if self._state_get("accent") in accent.VOICES else accent.of(self.speaker.voice)])
        self.title = self._state_get("title") or str(a.get("owner_title") or "sir")          # how he addresses you (manners.py)
        self.router.pinned = self._state_get("brain") or ""
        self.listener = Listener(self, self.cfg)
        self.listener.name_only = bool(self._state_get("name_only"))
        self.set_claps(self._state_get("claps") or "off", 0, keep=False)
        if self._state_get("ears_off"):
            self.listener.wake_enabled = False            # you told Angelic to stop listening: stays off
        from ..live import Live
        self.live = Live(self)                            # sees, hears and acts at once, while you want it (live.py)
        from ..env import computer as pc
        pc.set_speed(self._state_get("hand_speed") or "balanced")       # "move slower" is kept
        self.recording = None                             # a song being recorded (songs.py): set it to call it off
        self._current: str | None = None                  # the request being worked on right now
        self._chain: list[str] = []                       # that request plus what it corrected, oldest first
        self._superseded = False                          # it was replaced by your correction
        self._unfinished = ""                             # the job the last shutdown cut off, if any
        self.replying = False                             # the work is done; I'm just saying the answer
        self.ctx.extra["hud"] = self
        self.ctx.extra["say_progress"] = self.say_progress       # a tool that works for minutes tells how it's going
        from ..screen_context import ScreenContext
        self.ctx.extra["screen"] = ScreenContext()          # which app/window you're using (no screenshots)
        self.ctx.extra["on_tool_done"] = self.on_tool_done   # feeds the activity list and the Code view
        from .workbench import Workbench
        self.bench = Workbench(self.ctx, self.emit_sure, self.ask_panel)
        from ..brains import build_helpers
        self.ctx.extra["helpers"] = BrainRouter(build_helpers(self.cfg), None, notify=lambda m: None)

    # ── talking to the pages ──
    def _js(self, window, event: dict):
        """Send an event to the face/panel. Never blocks Angelic's work: a separate thread delivers it (if the
        display engine stops answering, the watchdog restarts Angelic instead of everything freezing)."""
        if not window:
            return
        js = f"window.angelic && window.angelic.onEvent({json.dumps(naming.deep(event))})"
        try:
            self._jsq.put_nowait((window, js))
        except queue.Full:
            pass  # display is behind; drop (e.g. voice-level updates)

    def _js_pump(self):
        while True:
            window, js = self._jsq.get()
            self._js_since = time.time()
            try:
                if hasattr(window, "run_js"):
                    window.run_js(js)
                else:
                    window.evaluate_js(js)
            except Exception as e:
                log.debug("js failed: %s", e)
            finally:
                self._js_since = 0.0

    def _display_alive(self) -> bool:
        """False if the face's display engine (WebView2) has died or stopped answering."""
        if self._js_since and time.time() - self._js_since > 20:
            return False
        try:
            import psutil
            kids = psutil.Process().children(recursive=True)
            return any((k.name() or "").lower() == "msedgewebview2.exe" for k in kids)
        except Exception:
            return True

    def restart(self, why: str):
        """Start a fresh Angelic and quit this one (used when the display engine dies)."""
        log.warning("restarting Angelic: %s", why)
        if not why.startswith("you asked"):
            from .. import guard
            guard.carry_on()
        exe = ROOT / ".venv" / "Scripts" / "pythonw.exe"
        for flags in (0x00000008 | 0x00000200 | 0x01000000, 0x00000008 | 0x00000200):
            try:  # detached, own process group, and (if allowed) outside any job that would kill it with us
                subprocess.Popen([str(exe if exe.exists() else sys.executable), "-m", "angelic.hud", "--restarted"],
                                 cwd=str(ROOT), creationflags=flags, close_fds=True)
                break
            except OSError:
                continue
        else:
            log.error("couldn't start a fresh Angelic")
        try:
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        os._exit(3)

    def emit(self, **event):
        if event["type"] == "reply" and event.get("text") and not event.pop("plain", False):
            event["text"] = self.mannerly(event["text"])
        self._js(self.panel, event)
        self.home.event(event)
        if event["type"] in ("state", "config", "panel"):
            self._js(self.dot, event)
        elif event["type"] in ("tool", "tool_done"):            # (the orb only needs to know that hands are at work, not on what)
            self._js(self.dot, {"type": event["type"]})

    def emit_sure(self, **event):
        """For things that mustn't get lost when the display is behind (a command's output): wait for room."""
        if self.panel:
            try:
                self._jsq.put((self.panel, f"window.angelic && window.angelic.onEvent({json.dumps(naming.deep(event))})"), timeout=5)
            except queue.Full:
                pass

    def set_state(self, state: str, text: str | None = None):
        self.state = state
        self.him("on_state", state)
        ev = {"type": "state", "state": state}
        if text:
            ev["text"] = text
        self.emit(**ev)
        self.update_dot()

    def level(self, v: float):
        if v > 0 and abs(v - self._last_level) < 0.03:
            return
        self._last_level = v
        if self._jsq.qsize() < 20:
            ev = {"type": "level", "v": round(float(v), 3)}
            if self.panel_open:
                self._js(self.panel, ev)
            self.home.event(ev)
        if self.is_man():
            self.character.body.level(v)                  # his mouth
            return
        if self._jsq.qsize() > 40:
            return                                        # never starve critical events (permission/question/reply)
        self._js(self.dot, {"type": "level", "v": round(float(v), 3)})

    def notice(self, text: str):
        log.info("notice: %s", text)  # behind-the-scenes housekeeping: logged, not shown in the chat

    def info(self) -> dict:
        from . import winutil
        return {"name": self.name, "short": self.short, "wake": self.listener.wake_ready,
                "transparent": self.transparent, "user": self.user,
                "festive": self.festive, "state": self.state, "docked": self.docked, "coding": self.coding, "theme": self._state_get("theme") or "dark",
                "hotkey": winutil.pretty_hotkey(self.hotkey_text) if self.hotkey_ok else ""}

    def set_theme(self, look: str):
        """The panel's own look: "dark", "light" or "auto" (as Windows has it)."""
        self._state_set("theme", look)
        self.config_changed()

    # ── special days ──
    def _facts(self) -> list:
        try:
            with self.memory.vault.lock:
                return list(self.memory.vault.facts.values())
        except Exception:
            return []

    def dress(self) -> bool:
        """Put on what today asks for (festive.py), or the look somebody wants to see for a moment. True if it changed."""
        from .. import festive
        off = self._state_get("festive") is False
        try:
            now = None if off else festive.today(facts=self._facts())
        except Exception:
            log.exception("what day it is")
            now = None
        if self.show_look and time.time() < self.show_look[1]:
            look = self.show_look[0]
            now = {"look": look, "name": festive.SAMPLE[look][0], "wish": festive.SAMPLE[look][1], "day": False, "people": []}
        else:
            self.show_look = None
        if now == self.festive:
            return False
        self.festive = now
        if self.character is not None:
            self.character.body.look.festive = now["look"] if now else ""
        log.info("dressed for: %s", now["look"] if now else "an ordinary day")
        self.config_changed()
        return True

    def set_festive(self, on: bool):
        """Special days on or off: the look and the wishes. Kept."""
        self._state_set("festive", on)
        self.show_look = None
        self.dress()

    def try_look(self, look: str, seconds: float = 60):
        """Show one of the looks now, for a minute."""
        self.show_look = (look, time.time() + seconds)
        self.dress()

    def wish(self) -> str:
        """Today's wish, if it hasn't been said yet today; it counts as said."""
        now = self.festive
        if not now or not now["day"] or self.show_look:
            return ""
        key = f"{datetime.date.today()} {now['wish']}"
        if self._state_get("wished") == key:
            return ""
        self._state_set("wished", key)
        return now["wish"]

    def _feast(self):
        """Called now and then: dress for the day, and say the wish when it is a good moment (they are here, and nothing is going on)."""
        from . import winutil
        from .. import festive
        self.dress()
        now, clock = self.festive, datetime.datetime.now()
        if not now or self.show_look or self.busy or self.locked or self.fullscreen or self.state != "idle" or self.speaker.speaking or self._asked_quiet() \
                or time.time() - self.started < 90 or winutil.idle_seconds() > 60:
            return
        if clock.hour < 7 and not (now["wish"] in ("Happy New Year", "Happy birthday") and clock.hour < 1):       # at night only what people stay up for
            return
        words, who = self.wish(), f", {self.user}" if self.user else ""
        if words:
            self.him("feel", "praise")
            self.say(f"{words}{who}!")
        key = f"{clock.date()} {', '.join(now['people'])}"
        if now["people"] and self._state_get("told_birthday") != key:
            self._state_set("told_birthday", key)
            names = festive._and(now["people"])
            self.say(f"Don't forget: today is {names}'s birthday. If you like, say \"sing happy birthday for {names.replace('your ', 'my ')}\" and I'll do it.")

    def config_changed(self):
        self.emit(type="config", **self.info())

    # ── his figure ──
    def is_man(self) -> bool:
        """Is Angelic the floating figure right now (and not the orb)?"""
        return self.character is not None and self.character.body.on

    def him(self, what: str, /, *a, **k):
        """Let the character know. Whatever goes wrong in there never reaches the work."""
        if self.character is not None:
            try:
                return getattr(self.character, what)(*a, **k)
            except Exception:
                log.exception("character: %s", what)
        return None

    def _start_character(self):
        from ..character import Character
        from ..tools import eyes
        from . import winutil
        from .body import Body
        mind = Character(self)
        mind.body = Body(on_click=self.toggle_panel, orb_at=lambda: tuple(v - DOT // 2 for v in self.face_anchor) if self.face_anchor else None,
                         changed=self.update_dot, blocked=lambda: [winutil.get_rect(self.hwnd_panel)] if self.panel_open else [],
                         private=lambda: bool(mind.last.get("private")), event=lambda kind: self.him("feel", kind), x=self._state_get("man_x"),
                         keep=lambda x: self._state_set("man_x", round(x)), dark=lambda: {"dark": True, "light": False}.get(self._state_get("theme")))
        self.character = self.ctx.extra["character"] = mind
        eyes.on_owner = lambda away: self.him("feel", "seen", away=away)      # only when a look that happens anyway recognises you
        mind.body.start(mind.form)
        mind.start()
        self.update_dot()
        if self.hcfg.get("guard_home", True):
            from ..home import Home
            work = self.ctx.extra.get("initiative")
            Home(lambda kind, what, front: self.him("feel", "home", kind=kind, what=what, front=front),
                 busy=lambda: self.busy or bool(work and time.time() - work.last_work < 8)).start(lambda: getattr(self, "quitting", False))

    # ── window plumbing ──
    def _edges(self, hwnd):
        from . import winutil
        try:
            return winutil.sample_edges(hwnd)
        except Exception:
            return None

    def _raw_show(self, hwnd: int, activate: bool):
        """Show a window; check it really is see-through (a known-fragile WebView2 trick) and repair if not."""
        from . import winutil
        before = self._edges(hwnd) if self.transparent else None
        winutil.show_window(hwnd, activate=activate)
        if before:
            threading.Thread(target=self._verify_transparency, args=(hwnd, before), daemon=True).start()

    def _verify_transparency(self, hwnd, before):
        from . import winutil
        for attempt in range(3):
            time.sleep(0.8)
            if not ctypes.windll.user32.IsWindowVisible(hwnd):
                return
            after = self._edges(hwnd)
            if not after or not any(a == GREY and b != GREY for a, b in zip(after, before)):
                return
            if attempt == 2:
                break
            log.warning("window not see-through; re-showing (attempt %d)", attempt + 1)
            winutil.hide_window(hwnd)
            time.sleep(0.4)
            winutil.show_window(hwnd, activate=False)
        log.warning("transparent windows unavailable; switching to solid backgrounds")
        self.transparent = False
        self.config_changed()

    def _face_rect_for(self, big: bool):
        from . import winutil
        ax, ay = self.face_anchor
        s = FACE_BIG if big else DOT
        wl, wt, wr, wb = winutil.work_area()
        if big and self.centered:  # nothing open / you're away: the face rests in the middle of the screen
            return (wl + wr) // 2 - s // 2, (wt + wb) // 2 - s // 2, s, s
        if not big:
            return ax - DOT, ay - DOT, DOT, DOT
        cx, cy = ax - DOT // 2, ay - DOT // 2             # grow around the small orb's centre...
        x = min(max(wl, cx - s // 2), wr - s)              # ...but stay on screen
        y = min(max(wt, cy - s // 2), wb - s)
        return x, y, s, s

    def keeps_away(self) -> bool:
        """You have an app open: he and the orb stay out of sight, unless you told him where to be."""
        return bool(self.apps_open and self.hcfg.get("only_when_curious", True) and not getattr(self.ctx.extra.get("character"), "order", None))

    def keep_away(self, on: bool):
        """"Hide while I work" / "keep me company": kept."""
        self.hcfg["only_when_curious"] = on
        self._state_set("only_when_curious", on)
        self.update_dot()

    def visit(self, seconds: float):
        """He comes out for a moment although an app is open: he is curious, or has something for you."""
        self.visit_until = max(self.visit_until, time.time() + seconds)
        self.update_dot()

    def _he_shows(self) -> bool:
        from .blueprint import is_open as map_open
        active = self.state in ACTIVE
        if self.home.shown or map_open():                 # he is the whole home screen (or the map of himself): a second one of him flying about is one too many
            return False
        if self._was_active and not active:               # his answer is out: he doesn't vanish on the last word
            self.visit_until = max(self.visit_until, time.time() + 4)
        self._was_active = active
        return not (self.locked or self.stealth or self.user_hid_dot or not active and (self.fullscreen or self.keeps_away() and time.time() > self.visit_until))

    def update_dot(self):
        """The face shows unless the laptop is locked, Angelic is working on the screen, or you hid it.
        When idle it's a faint little orb that also steps aside while you're busy in another app or a
        full-screen app; when Angelic listens, thinks or speaks it grows into the full face."""
        from . import blueprint, winutil
        if not self.hwnd_dot or not self.face_anchor:
            return
        with self._face_lock:
            active = self.state in ACTIVE
            if self.is_man():             # he takes the orb's place; he sees to it himself that he isn't in your way
                if self.dot_shown:
                    winutil.hide_window(self.hwnd_dot)
                    self.dot_shown = False
                    self._js(self.dot, {"type": "vanish"})          # it draws nothing while it can't be seen
                self.character.body.show(self._he_shows(), soft=not (self.locked or self.stealth))
                return
            centered = self.centered and not self.panel_open
            out_of_your_way = ((self.fullscreen or self.user_busy or self.keeps_away()) and not active and not self.panel_open
                               and not centered)
            want = not (self.locked or self.stealth or self.user_hid_dot or out_of_your_way or self.home.shown or blueprint.is_open())
            big = want and (active or centered) and not self.panel_open
            mode = (big, centered)
            if want and (mode != self._face_mode or not self.dot_shown):
                self._face_mode = mode
                rect = self._face_rect_for(big)
                if self.dot_shown:
                    # WebView2 loses its see-through background if resized while visible:
                    # hide, resize, show again (a blink too short to notice)
                    winutil.hide_window(self.hwnd_dot)
                    self.dot_shown = False
                    self._js(self.dot, {"type": "vanish"})          # it draws nothing while it can't be seen
                winutil.set_rect(self.hwnd_dot, *rect)
                self._face_rect = winutil.get_rect(self.hwnd_dot)
                self.face_big = big
            if want and not self.dot_shown:
                self._raw_show(self.hwnd_dot, activate=False)
                self.dot_shown = True
                self._js(self.dot, {"type": "appear"})
            elif not want and self.dot_shown:
                winutil.hide_window(self.hwnd_dot)
                self.dot_shown = False
                self._js(self.dot, {"type": "vanish"})

    def _size_kind(self) -> str:
        return "code" if self.coding else "dock" if self.docked else "chat"

    def _limits(self, kind: str) -> tuple[tuple[int, int], tuple[int, int]]:
        from . import winutil
        wl, wt, wr, wb = winutil.work_area()
        low = max(CODE_MIN, DOCK_MIN) if kind == "code" and self.docked else {"chat": CHAT_MIN, "dock": DOCK_MIN, "code": CODE_MIN}[kind]
        return low, (wr - wl - 12, wb - wt - 12)

    def _panel_size(self) -> tuple[int, int]:
        """The panel's size: small for chatting, wider and taller for the Code view or while Angelic's browser sits inside it.
        Each has its own size, remembered from the last time you dragged it."""
        kind = self._size_kind()
        (lw, lh), (mw, mh) = self._limits(kind)
        w, h = getattr(self, f"{kind}_size")
        return max(min(lw, mw), min(int(w), mw)), max(min(lh, mh), min(int(h), mh))

    def _set_size(self, w: float, h: float):
        kind = self._size_kind()
        (lw, lh), (mw, mh) = self._limits(kind)
        size = (max(min(lw, mw), min(int(w), mw)), max(min(lh, mh), min(int(h), mh)))
        setattr(self, f"{kind}_size", size)
        self._state_set(f"{kind}_size", list(size))
        if self.panel_open:
            self._relayout_panel()

    def resize_panel(self, grow_w: float, grow_h: float):
        """You dragged the panel's edge or corner."""
        w, h = self._panel_size()
        self._before_max = None
        self._set_size(w + grow_w, h + grow_h)

    def toggle_max(self):
        """As big as the screen allows, and back."""
        kind, size = self._size_kind(), self._panel_size()
        big = self._limits(kind)[1]
        if size[0] >= big[0] - 8 and size[1] >= big[1] - 8:
            back = self._before_max if self._before_max and self._before_max[0] == kind else None
            self._before_max = None
            self._set_size(*(back[1] if back else {"chat": (PANEL_W, PANEL_H), "dock": DOCK_DEFAULT, "code": CODE_DEFAULT}[kind]))
        else:
            self._before_max = (kind, size)
            self._set_size(*big)

    def set_code_mode(self, on: bool):
        """The Code view opened or closed: it needs more room than the chat."""
        if on == self.coding:
            return
        was = self._panel_size()
        self.coding = on
        if self.panel_open and self._panel_size() != was:
            self._relayout_panel()

    def _place_panel(self):
        from . import winutil
        pw, ph = self._panel_size()
        l, t, r, b = (*(v - DOT for v in self.face_anchor), *self.face_anchor) if self.is_man() else winutil.get_rect(self.hwnd_dot)
        wl, wt, wr, wb = winutil.work_area()
        x = min(max(wl + 6, r - pw + 6), wr - pw - 6)
        y = t - ph + 10 if t - ph + 10 >= wt else b - 10
        y = min(max(wt + 6, y), wb - ph - 6)
        winutil.set_rect(self.hwnd_panel, x, y, pw, ph)

    # ── Angelic's browser, docked inside the chat panel ──
    def ui_invoke(self, fn):
        """Run fn on the chat panel's UI thread (Angelic's browser window is built and lives there)."""
        from System import Action
        native = self.panel.native
        box: dict = {}

        def run():
            try:
                box["v"] = fn()
            except Exception as e:
                box["e"] = e
        if native.InvokeRequired:
            native.Invoke(Action(run))
        else:
            run()
        if "e" in box:
            raise box["e"]
        return box.get("v")

    def dock_wanted(self) -> bool:
        return bool(self.hcfg.get("browser_in_panel", True)) and not self.browser_floating and bool(self.hwnd_panel)

    def _relayout_panel(self):
        """Resize/move the open panel (hidden for a blink: WebView2 loses see-through if resized while shown)."""
        from . import winutil
        mine = winutil.foreground() == self.hwnd_panel
        winutil.hide_window(self.hwnd_panel)
        self._place_panel()
        self._raw_show(self.hwnd_panel, activate=mine)       # (you keep typing where you were)

    def dock_browser(self, focus: bool = False):
        """Show Angelic's browser inside the chat panel (whenever Angelic uses its browser)."""
        with self._dock_lock:
            self.browser_floating = False
            was = self.docked
            self.docked = True
            if self.stealth:
                return                      # it appears with the panel when Angelic steps back in
            if not self.panel_open:
                self.show_panel(focus=focus)
            elif not was:
                self._relayout_panel()
            self.emit(type="dock", open=True)   # the page reports where the browser area is -> _place_browser
        if was and self._slot:
            self._place_browser()

    def set_dock_slot(self, x, y, w, h, inner_w):
        from . import winutil
        l, t, r, b = winutil.get_rect(self.hwnd_panel)
        scale = (r - l) / float(inner_w) if inner_w else 1.0
        self._slot = (x * scale, y * scale, w * scale, h * scale)
        self._place_browser()

    def _place_browser(self):
        from . import winutil
        from ..browser_pane import current_browser
        if not (self.docked and self.panel_open and not self.stealth and self._slot):
            return
        b = current_browser()
        if b is None:
            return
        l, t, _, _ = winutil.get_rect(self.hwnd_panel)
        x, y, w, h = self._slot
        try:
            b.dock_to(self.hwnd_panel, int(l + x), int(t + y), int(w), int(h))
        except Exception:
            log.exception("couldn't place the browser in the panel")

    def undock(self, mode: str = "close"):
        """close: put the browser away (keeps its pages). float: pop it out into its own window."""
        from ..browser_pane import current_browser
        with self._dock_lock:
            b = current_browser()
            self.browser_floating = mode == "float"
            if self.docked:
                self.docked = False
                self.emit(type="dock", open=False)
                if b is not None:
                    b.float_window(show=mode == "float")
                if self.panel_open:
                    self._relayout_panel()
            elif b is not None:
                b.float_window(show=mode == "float")

    def redock(self):
        self.browser_floating = False
        self.dock_browser(focus=False)

    def resize_dock(self, grow_w: float, grow_h: float):
        """You dragged the panel's corner: grow (or shrink) the panel and the browser inside it."""
        if self.docked:
            self.resize_panel(grow_w, grow_h)

    def cycle_dock_size(self):
        from . import winutil
        wl, wt, wr, wb = winutil.work_area()
        sizes = [(860, 520), (1040, 640), (wr - wl - 24, wb - wt - 24)]
        cur = self._panel_size()
        nxt = next((s for s in sizes if s[0] > cur[0] + 10), sizes[0])
        if self.docked:
            self._set_size(*nxt)
        else:
            self.dock_size = nxt
            self._state_set("dock_size", list(nxt))

    def show_panel(self, focus: bool = True):
        from . import winutil
        if not self.hwnd_panel:
            return
        self._panel_gen += 1
        if not self.panel_open:
            self.panel_open = True
            self.update_dot()            # the face shrinks back to the small orb under the panel
            self._place_panel()
            self._raw_show(self.hwnd_panel, activate=focus)
        if focus:
            winutil.bring_to_front(self.hwnd_panel)
        if self.taskbar and (self.question or self.permissions) and winutil.foreground() != self.hwnd_panel:
            self.taskbar.call()              # you're busy elsewhere: orange until you look
        self.emit(type="show", focus=focus)
        self.emit(type="panel", open=True)
        if self.docked:
            self.emit(type="dock", open=True)   # the browser comes back inside the panel

    def hide_panel(self, instant: bool = False):
        from . import winutil
        if not self.panel_open:
            return
        self._panel_gen += 1
        gen = self._panel_gen
        self.emit(type="hide")
        self.emit(type="panel", open=False)
        if self.docked:
            from ..browser_pane import current_browser
            b = current_browser()
            if b is not None:
                try:
                    b.hide_docked()
                except Exception:
                    pass
        if self.listener.mode == "record" and not self.voice_perm:
            self.listener.cancel()
            self.set_state("idle")

        def later():
            if not instant:
                time.sleep(0.25)
            if gen == self._panel_gen:
                winutil.hide_window(self.hwnd_panel)
                self.panel_open = False
                self.update_dot()
        if instant:
            later()
        else:
            threading.Thread(target=later, daemon=True).start()

    def toggle_panel(self):
        if self.panel_open:
            self.hide_panel()
        else:
            self.show_panel(focus=True)

    def enter_stealth(self):
        """Get out of the way before working on the screen, apps or browser."""
        from . import winutil
        if self.stealth:
            return
        self.stealth = True
        self._panel_before_stealth = self.panel_open
        from . import blueprint
        blueprint.close()                        # he has to see your screen, not the map of himself
        if self.panel_open:
            self.hide_panel(instant=True)
        self.update_dot()
        if self.hwnd_dot:
            winutil.hide_window(self.hwnd_dot)
        time.sleep(0.3)  # let the screen repaint before a screenshot

    def leave_stealth(self):
        if not self.stealth:
            return
        self.stealth = False
        self.update_dot()
        if self._panel_before_stealth:
            self.show_panel(focus=False)

    # ── summoning ──
    def _hands_free(self) -> bool:
        """May the panel take the keyboard? Not while you're typing: what you type would land in it."""
        from . import winutil
        return winutil.foreground() == self.hwnd_panel or winutil.idle_seconds() > 3

    def on_hotkey(self):
        self.toggle_panel()

    def on_trigger(self, with_request: bool):
        if with_request:
            self.set_state("thinking", "Understanding")

    def start_listening(self):
        if self.busy and not (self.voice_perm or self.question):
            return
        self.listener.allow_mic()
        self.listener.begin(follow_up=bool(self.question))

    def cancel_listening(self):
        self.listener.cancel()
        self.emit(type="hearing", text="")
        self.set_state("asking" if self.permissions else "idle")

    def _on_song(self, style: str, bpm: float = 0):
        self.singing = bool(style)
        self.him("on_song", style, bpm)

    def now_saying(self) -> str:
        return getattr(self.speaker, "now_saying", "") or ""

    def wake_allowed_while_speaking(self) -> bool:
        """Can your voice interrupt me while I talk? Ears on, no yes/no question by voice, not locked."""
        if not self.listener.wake_enabled or self.voice_perm:
            return False
        return not self.locked or bool(self.hcfg.get("listen_when_locked", False))

    def wake_allowed(self) -> bool:
        # While working Angelic keeps listening (so you can correct or stop it), but not while it talks.
        if self.voice_perm or self.state in ("asking", "listening", "speaking") or self.speaker_busy():
            return False
        return not self.locked or bool(self.hcfg.get("listen_when_locked", False))

    # ── what the ears report ──
    def on_heard(self, text: str):
        log.info("heard: %s", "[contains a password or code: not logged]" if SECRET.search(text) else text)
        self._beside_orb("" if SECRET.search(text) else text, 3.5)       # the exact words, for a moment
        if not SECRET.search(text):
            try:
                from .. import heard
                heard.learn(text)                # "I said X, but you wrote Y"
            except Exception:
                log.exception("learning a correction")
        if self.voice_perm:
            self.emit(type="hearing", text="")
            pid = self.voice_perm
            answer = yes_or_no(text)
            if answer and time.time() - getattr(self, "fed_at", 0) < 60:
                log.warning("a yes from a played recording doesn't count as yours")
                return
            if answer is not None:
                self.answer_permission(pid, answer, "your voice")
            else:
                self.set_state("asking", "Say yes or no, or use the buttons")
            return
        self.emit(type="you", text=text, voice=True)
        self.asked_at = time.time()
        self.submit(text, voice=True)

    def on_guest(self, name: str, text: str):
        """A guest I know has spoken (guests.py). This never goes to the agent, the memory or an open question."""
        from . import guests
        self.emit(type="hearing", text="")
        self._beside_orb("")
        if SECRET.search(text) or self.voice_perm or self.question or self.permissions:
            self.listener.resume()
            return
        if guests._STOP.fullmatch(text):
            self.speaker.stop()
            self.listener.resume()
            self.set_state("idle")
            return
        self.emit(type="you", text=f"{name}: {text}", voice=True)
        self.jobs.put({"kind": "guest", "name": name, "text": text})

    def say_plain(self, text: str):
        """Spoken now, on this thread, to whoever is there: without "sir"."""
        was, self._with_guest = self._with_guest, True
        try:
            self.set_state("speaking")
            self.speaker.say(text)
        finally:
            self._with_guest = was

    def show_words(self, text: str, seconds: float):
        """Words to read aloud, beside the orb when the panel is closed."""
        if not self.panel_open and self.is_man():
            self.character.body.say(text)
        self._beside_orb(text, seconds)

    def on_words(self, text: str):
        """What you are saying, while you are still saying it (a first, rough hearing; the exact words replace it)."""
        text = "" if SECRET.search(text) else text
        self.emit(type="hearing", text=text)
        self._beside_orb(text)
        if text and not self.panel_open and not self.stealth and self.is_man():      # the panel is closed: beside his figure then
            last = text.split()[-18:]
            self.character.body.say(("... " if len(text.split()) > 18 else "") + " ".join(last))

    def _beside_orb(self, text: str, seconds: float = 5.0):
        """Your words next to the orb when the panel is closed (caption.py)."""
        try:
            if text and (self.panel_open or self.stealth or self.locked or self.is_man() or not self.dot_shown):
                text = ""
            self.caption.say(text, self._face_rect, seconds)
        except Exception:
            log.exception("caption beside the orb")

    def meant_for_me(self, text: str, how: str, since: float, others: float) -> bool:
        """Was that said to me? (forme.py)"""
        from . import forme
        from .listen import COMMAND
        if self.voice_perm or self.permissions or getattr(self, "alarm_ringing", False):
            return True
        open_question = self.question
        if open_question:                             # an answer, or talk in the room while my question is open?
            choices = [str(c).lower() for c in open_question.get("choices") or []]
            said = text.lower().strip(" .!?")
            if how in ("name", "mic", "over") or yes_or_no(text) is not None or STOP_NOW.match(text) or SECRET.search(text) or any(said in c or c in said for c in choices if said):
                return True
        else:
            sure = forme.judge(text, how, since, others, lambda t: bool(COMMAND.match(t)))
            if sure is not None:
                return sure
        if SECRET.search(text):
            return False
        last = str(open_question.get("question") or "") if open_question else \
            next((m["content"] for m in reversed(self.memory.recent_messages(4)) if m["role"] == "assistant"), "")
        box: dict = {}

        def ask():
            try:
                resp = self.ctx.extra["helpers"].complete(lambda b: forme.question(text, str(last), since, others, bool(open_question)), max_tokens=700, role="fast")[1]
                box["said"] = forme.verdict(resp.choices[0].message.content or "")
            except Exception as e:
                log.info("couldn't ask whether that was for me: %s", e)
        t = threading.Thread(target=ask, name="for-me", daemon=True)
        t.start()
        t.join(3)
        said = box.get("said")
        log.info("was that for me? %s", {True: "yes", False: "no", None: "not known"}[said])
        if said is None:                              # nobody could say: only when the two of us are clearly talking, or it answers my question
            return others > 25 and (bool(open_question) or since < 20)
        return said

    def on_not_for_me(self):
        self.emit(type="hearing", text="")
        self._beside_orb("")
        self.emit(type="notice", text=f"I took that as not meant for me. If it was, say \"{self.short}\" first.")
        self.listener.resume()
        if not self.busy:
            self.set_state("idle")

    def _who_i_listen_to(self, text: str, voice: bool) -> bool:
        """"I'm not talking to you", "only answer when I say your name", "you can answer without your name", "only listen when I clap"."""
        from . import claps, forme
        asked = claps.order(text)
        if asked and asked[0] == "learn":
            if self.busy:
                return False
            self.memory.add_message("user", text)
            threading.Thread(target=lambda: self._quick_reply(claps.learn(self), voice), name="learn-claps", daemon=True).start()
            return True
        if asked:
            self.memory.add_message("user", text)
            self._quick_reply(self.set_claps(*asked), voice)
            return True
        if forme.NOT_YOU.match(text):
            if self.busy and time.time() - getattr(self, "asked_at", 0) < 40:
                self.stop()                          # I had just started on something that wasn't for me
            self.memory.add_message("user", text)
            self._quick_reply(f"Okay. Say {self.short} when you need me.", voice)
            self.listener.convo_until = 0.0
            self.listener.others_at = time.time()
            return True
        for rule, on, said in ((TYPED_QUIET, False, "Okay. When you type, I'll answer in writing only."), (TYPED_ALOUD, True, "Okay. From now on I always say my answers, also when you type.")):
            if rule.fullmatch(text):
                self._state_set("speak_typed", on)
                self.memory.add_message("user", text)
                self._quick_reply(said, voice)
                return True
        for rule, only in ((forme.NAME_ONLY.match, True), (forme.name_free, False)):
            if rule(text):
                self.memory.add_message("user", text)
                self._quick_reply(self.set_needs_name(only), voice)
                return True
        return False

    def set_needs_name(self, only: bool) -> str:
        """Must they say his name first? Kept until they change it."""
        self.listener.name_only = only
        self._state_set("name_only", only)
        return f"Okay. From now on I only answer when you say {self.short}." if only else "Okay. You can talk to me without my name."

    def set_claps(self, mode: str, times: int = 0, keep: bool = True) -> str:
        """Claps and finger snaps wake him (claps.py): off, also, only, or "times" to change just how many. Kept until they change it."""
        from .claps import MODES, Claps
        was = self._state_get("claps") or "off"
        times = times or int(self._state_get("clap_times") or 2)
        if mode == "times":
            mode = was if was != "off" else "also"
        if mode not in MODES:
            return "Error: mode is off, also or only."
        if keep:
            self._state_set("claps", mode)
            self._state_set("clap_times", times)
        ears = self.listener
        ears.clap_mode = mode
        ears.claps = None if mode == "off" else Claps(times, self._state_get("clap_ref"))
        if mode != "off" and keep and not ears.wake_enabled:
            self.set_ears(True)
        many = {1: "Clap or snap once", 2: "Clap or snap your fingers twice", 3: "Clap or snap three times"}[max(1, min(3, times))]
        if mode == "off":
            return f"Okay. I no longer listen for claps. Say {self.short} when you need me."
        said = f"Okay. {many} and I'll listen" + (". Until then I don't listen to what you say." if mode == "only" else f"; saying {self.short} still works too.")
        if times == 1:
            said += " One clap is easier to mistake for another noise than two."
        return said + " (If I miss it, say or type \"learn my clap\".)"

    def set_speak_typed(self, on: bool) -> str:
        self._state_set("speak_typed", on)
        return "Okay. From now on I always say my answers, also when you type." if on else "Okay. When you type, I'll answer in writing only."

    def _answers_question(self, text: str, remote: bool = False) -> bool:
        """While a clarifying question is open, what you type or say is its answer ("stop" still stops)."""
        if not self.question:
            return False
        if remote:
            log.warning("ignored a control-socket answer to an open clarifying question")
            return True
        said, q = text.strip(" .!").lower(), self.question
        offered = said not in ("stop", "cancel", "abort") and (        # "Delete it or leave it?" - "leave it" is an answer
            said in [str(c).strip(" .!").lower() for c in q.get("choices") or []] or
            said.startswith("leave") and said in str(q.get("question") or "").lower())
        if STOP_NOW.match(text) and not offered:
            self.stop()
        elif WAIT_NOW.match(text) and not offered:
            self.emit(type="reply", text="Okay, take your time. The question stays open.")
        else:
            self.answer_question(text)
        self.listener.resume()
        return True

    def _answers_permission(self, text: str, voice: bool, remote: bool = False) -> bool:
        """You typed "yes" / "no" while a yes/no question is on the panel: that's its answer, not a new request."""
        if voice or not self.permissions or STOP_NOW.match(text):
            return False
        answer = yes_or_no(text)
        if answer is None or len(text.split()) > 8:
            return False
        if answer and remote:
            log.warning("a yes through the control socket doesn't count: only you can allow something")
            return True
        self.memory.add_message("user", text)
        self.answer_permission(list(self.permissions)[-1], answer, "the control socket" if remote else "typing")
        return True

    def on_heard_nothing(self, follow_up: bool):
        self.emit(type="hearing", text="")
        if self.question:
            self.set_state("asking", "Type or say your answer")
            return
        if self.voice_perm or self.permissions:
            self.set_state("asking")
            return
        self.listener.resume()
        self.set_state("idle")

    def on_other_voice(self):
        self.emit(type="reply", text="I heard my name, but the voice didn't sound like yours, so I left it. If that was you, say or type "
                                     "\"learn my voice\" and I'll learn it again.")

    def on_unclear(self, text: str):
        """Without internet the laptop's own small model listens; what it isn't sure of is asked again, not done."""
        self.emit(type="hearing", text="")
        self.emit(type="reply", text=f"I didn't catch that properly. It sounded like \"{text[:120]}\". Please say it again, or type it.")
        self.listener.keep_open()
        self.listener.resume()
        if not self.busy:
            self.set_state("idle")

    def on_heard_error(self, msg: str):
        self.emit(type="hearing", text="")
        if not self.busy:
            self.listener.resume()
        self.set_state("error", "Couldn't hear you")
        self.emit(type="reply", text=f"I couldn't turn your voice into text: {msg}")
        threading.Timer(4, lambda: self.state == "error" and self.set_state("idle")).start()

    def speaker_busy(self) -> bool:
        return bool(getattr(self.speaker, "speaking", False))

    # ── turning the ears off / on ──
    def set_ears(self, on: bool) -> str:
        if on and self.listener.mic_off:
            from ..config import save_settings
            self.listener.allow_mic()
            save_settings({"allowed": {"microphone": True}})
        self.listener.set_wake(on)
        self._state_set("ears_off", not on)
        if on:
            self.listener.resume()
            return f"I'm listening again. Just say \"{self.short}\" or talk to me."
        return ("Okay, I've stopped listening to your voice. To turn my ears back on, type \"start listening\", "
                f"or use \"Listen for {self.short}\" in my tray menu. The mic button still works for one request.")

    def close_own_browser(self) -> str:
        from ..browser_pane import current_browser
        b = current_browser()
        if b is None or not (self.docked or b.visible()):
            return "My browser isn't open."
        try:
            b.hide()
        except Exception:
            log.exception("couldn't close my browser")
            return "I couldn't close my browser."
        return "Closed my browser (its pages are kept for next time)."

    def aloud(self, voice: bool) -> bool:
        """Does he say this answer? Always when you spoke; when you typed, unless you told him not to."""
        kept = self._state_get("speak_typed")
        return voice or bool(self.hcfg.get("speak_typed_replies", True) if kept is None else kept)

    def _quick_reply(self, text: str, voice: bool):
        """Answer straight away (no AI needed), even in the middle of a task."""
        self.listener.keep_open()
        self.emit(type="reply", text=text)
        self.memory.add_message("assistant", text)
        self.listener.resume()
        if self.aloud(voice) and not self.busy:
            self.say(text.split(". ")[0] + ".")
        elif not self.busy:
            self.set_state("idle")

    def _alarm_reply(self, text: str, voice: bool) -> bool:
        """"stop" / "ok" while an alarm rings silences it; "snooze (for 5 minutes)" right after one pushes it back.
        Handled here, instantly, without asking a brain - and without stopping a task that's running."""
        ringing = getattr(self, "alarm_ringing", False)
        recent = ringing or time.time() - getattr(self, "alarm_at", 0) < 300
        if not recent:
            return False
        m = SNOOZE.match(text)
        if m:
            self.silence_alarm()
            from ..core import when as when_
            mins = (when_.duration(text) or 600) / 60
            item = self.scheduler.snooze(None, mins)
            self.memory.add_message("user", text)
            self._quick_reply(f"Snoozed for {mins:.0f} minutes." if item else "There's nothing to snooze.", voice)
            return True
        if ringing and (STOP_NOW.match(text) or ALARM_OFF.match(text)):
            self.silence_alarm()
            if voice:
                self.owner_spoke = time.time()       # your own voice: the guard gives you two minutes
            self.memory.add_message("user", text)
            self.emit(type="reply", text="Alarm off.")
            return True
        return False

    def _self_exit_cmd(self, text: str, voice: bool) -> bool:
        """Direct quit / restart commands (works even with trailing clauses like '. I no longer need you for the day',
        even while busy, and even if the floating figure isn't running)."""
        t = (text or "").strip()
        if not t or re.search(r"\b(?:don'?t|do not|never|not)\b[^.?!]{0,20}\b(?:close|quit|exit|shut|turn|restart|reboot)\b", t, re.I):
            return False
        first = re.split(r"[.!?\n;]|(?:\s+(?:because|since|i\s+(?:no longer|don'?t)\s+need|for\s+the\s+(?:day|night)|for\s+today|until|thanks|thank you)\b)", t, maxsplit=1, flags=re.I)[0].strip(" ,")
        pre = r"^\W*(?:(?:hey|hi|ok(?:ay)?|please|abeg|now|so|alright)\W+)*(?:angelic\W+)?(?:please\W+)?"
        post = r"(?:\W+(?:please|now|angelic|for me|abeg|for today|for now|for the day|for the night))*\W*$"
        is_quit = bool(re.match(pre + r"(?:close|shut ?down|turn off|switch off|quit|exit|stop|end)\s+yourself" + post, first, re.I)
                       or re.match(pre + r"(?:quit|exit|close|shut ?down)\s+(?:angelic|angelic celestial planetary ai)" + post, first, re.I))
        is_restart = bool(re.match(pre + r"(?:restart|reboot|relaunch|reload)\s+(?:yourself|angelic|angelic celestial planetary ai)" + post, first, re.I))
        if not (is_quit or is_restart):
            return False
        if self.agent is not None:
            self.agent.cancel.set()
        self.speaker.stop()
        self.memory.add_message("user", text)
        if is_quit:
            msg = "Closing down now. Have a good rest."
            self.emit(type="reply", text=msg)
            self.memory.add_message("assistant", msg)
            if self.aloud(voice):
                threading.Thread(target=self.speaker.say, args=(msg,), daemon=True).start()
            threading.Timer(2.2 if self.aloud(voice) else 0.4, self.quit).start()
        else:
            msg = "Restarting myself now. I'll be right back."
            self.emit(type="reply", text=msg)
            self.memory.add_message("assistant", msg)
            if self.aloud(voice):
                threading.Thread(target=self.speaker.say, args=(msg,), daemon=True).start()
            threading.Timer(2.2 if self.aloud(voice) else 0.4, lambda: self.restart("you asked me to restart")).start()
        return True

    # ── doing the work ──
    def submit(self, text: str, voice: bool = False, remote: bool = False, from_live: bool = False, words: str | None = None):
        """remote: it came through the control socket, so it can never allow anything. from_live: live mode hands a bigger job over;
        the task is a model's wording then, and `words` is what the user really said."""
        text = naming.into(text)
        told = {"origin": "remote" if remote else "live" if from_live else "voice" if voice else "typed", "words": words}
        if tells_secret(text):
            # A password / code was said or typed: it goes no further than this line.
            if self.busy:
                self.agent.cancel.set()
            self.memory.add_message("user", "[a message with a password or code: not kept]")
            self._quick_reply(
                "Please don't tell me passwords or codes: anything you say goes to online speech and AI services, "
                "and that one was already transcribed. If it's a real password, change it. For sign-ins I open the "
                "page and you type the password yourself (my browser stays signed in after that). Say \"show your "
                "browser\" if it's hidden.", voice)
            return
        if getattr(self, "alarm_ringing", False) and self._alarm_reply(text, voice):
            return                    # the alarm first: "snooze" isn't the answer to an open question
        if self._answers_question(text, remote=remote) or self._answers_permission(text, voice, remote):
            return
        if self._alarm_reply(text, voice):
            return
        if not remote and self._self_exit_cmd(text, voice):
            return
        if self._who_i_listen_to(text, voice):
            return
        self.from_afar = remote                   # (a program that types for you can't switch on what watches you)
        try:
            said = self.him("heard", text)
        finally:
            self.from_afar = False                # about himself: "be still", "turn into the orb", "why did you do that?"
        if said:
            self.memory.add_message("user", text)
            self._quick_reply(said, voice)
            return
        self.him("told", text)
        if not from_live and self._live_word(text, voice):
            return
        if EARS_OFF.match(text):
            self.memory.add_message("user", text)
            self._quick_reply(self.set_ears(False), voice)
            return
        if EARS_ON.match(text):
            self.memory.add_message("user", text)
            self._quick_reply(self.set_ears(True), voice)
            return
        if CLOSE_MY_BROWSER.search(text) and not self.busy:
            said = self.close_own_browser()
            if "isn't open" not in said or re.search(r"\b(your|ur|angelic)\b", text, re.I):   # else "the browser window" is Chrome
                self.memory.add_message("user", text)
                self._quick_reply(said, voice)
                return
        from ..core import runtime
        working = self.busy and self._current is not None and not self.replying
        if STOP_NOW.match(text) and time.time() < getattr(self, "power_until", 0):
            # "cancel" while a shutdown / restart is counting down means the countdown
            self.power_until = 0
            self.stop()
            self.jobs.put({"kind": "ask", "text": "cancel the shutdown", "voice": voice, **told})
            return
        if working and WAIT_NOW.match(text):
            self.memory.add_message("user", text)
            self.pause_task()
            return
        if runtime.paused() and GO_ON.match(text):
            self.memory.add_message("user", text)
            self.resume_task()
            return
        # "pause" when I wasn't talking is about your music or video
        media = re.match(r"\W*(?:angelic\W+)?pause\b", text, re.I) and not self.busy and not self.speaker_busy() and \
            time.time() - getattr(self, "barged_at", 0) > 20
        if not working and not media and (STOP_NOW.match(text) or WAIT_NOW.match(text)):
            # nothing running (maybe I was just talking): be quiet, nothing to send to a brain
            self.speaker.stop()
            if self.recording is not None and not self.speaker_busy() and re.search(r"\b(?:stop|cancel|forget|never ?mind)\b", text, re.I) and time.time() - getattr(self, "barged_at", 0) > 20:
                self.recording.set()                 # the song I was recording isn't wanted any more
                self.emit(type="reply", text="Okay, I dropped the song.")
            runtime.resume()
            self.listener.resume()
            if not self.busy:
                self.set_state("idle")
            return
        if self.replying and self.speaker.speaking:       # the job is done and he is only talking: a new order doesn't wait for the end of it
            log.info("cut short: you asked for something new")
            self.speaker.stop()
        if working:
            # You spoke while Angelic was still working: stop, or switch to your correction straight away.
            if STOP_NOW.match(text):
                log.info("stopped by you mid-task")
                self.stop()
                self.listener.resume()
                return
            if self._side_answer(text, voice):
                return
            if HOW_FAR.match(text):
                self.memory.add_message("user", text)
                self._how_far(voice)
                return
            if KIND_WORD.match(text):
                log.info("a kind word mid-task: carrying on")
                self.listener.resume()
                return
            if voice and len(text.split()) <= 2 and not CORRECTS.search(text):
                log.info("ignored a stray word mid-task: %r", text[:40])
                self.listener.resume()
                return
            log.info("correction while working on %r: %r", self._current[:60], text[:80])
            self._superseded = True
            self.agent.cancel.set()
            runtime.resume()
            self.speaker.stop()
            try:
                from ..core import orchestrator as orch
                so_far = orch.stop_report(self.agent.db, self.agent.task_id).replace("Okay, I stopped. ", "")
            except Exception:
                so_far = ""
            chain = list(dict.fromkeys(self._chain))[-3:]     # the request and its corrections, in your own words
            context = ("[I said this while you were still working on my previous request (" +
                       ", then ".join(f'"{c[:300]}"' for c in chain) + f"), so you stopped that. Where it got to: "
                       f"{so_far} If this corrects or changes it, redo the request the corrected way: keep what's "
                       "still right, don't repeat finished steps, and undo or redo only what the change affects. If "
                       "it's something new, just do this.]")
            self.listener.resume()
            self.jobs.put({"kind": "ask", "text": text, "voice": voice, "context": context, "chain": chain, **told})
            return
        if self.live.on and not from_live:
            self.live.text(text, remote=remote)
            return
        mind = self.ctx.extra.get("initiative")
        about = mind.about(text) if mind else ""
        self.jobs.put({"kind": "ask", "text": text, "voice": voice, "context": about, "outside": "what was on the screen" if about else "", **told})

    def _live_word(self, text: str, voice: bool) -> bool:
        """"Go live", "stop live", "you can look at my chats": live mode on and off (live.py)."""
        from .. import live
        if self.live.on and live.NOT_LOOK.search(text):
            self.live.end("you asked")
            return False                              # (observer.py stops the all-day reading as well)
        if live.OFF.match(text) and self.live.on:
            said = self.live.end("you asked")
        elif live.ON.match(text):
            said = self.live.start(voice)
            if self.live.on and self.panel_open and voice:
                self.hide_panel()
        elif self.live.on and live.CHATS_OK.match(text):
            self.live.chats_ok = True
            said = "Okay, until live mode ends I can see your chats and mail."
        else:
            return False
        self.memory.add_message("user", text)
        self._quick_reply(said, voice)
        return True

    def _how_far(self, voice: bool):
        """"How far?", "are you done?" in the middle of a task: said from the plan, the work carries on."""
        try:
            steps = self.agent.db.steps(self.agent.task_id)
        except Exception:
            steps = []
        now = next((s for s in steps if s["status"] == "running"), None)
        done = sum(1 for s in steps if s["status"] == "done")
        reply = (f"Still on it: {done} of {len(steps)} steps done. Now: {now['text'][:120]}." if now else
                 f"Still on it: {(self._current or 'your request')[:100]}")
        self.memory.add_message("assistant", reply)
        self.emit(type="reply", text=reply)
        if self.aloud(voice):
            self._announce(reply)
        self.listener.resume()

    def _side_answer(self, text: str, voice: bool) -> bool:
        """"What's the time?", "volume down" in the middle of a task: answered on the side, the task carries on."""
        from .. import instant
        if not instant.is_side_request(text):
            return False

        def run():
            reply = instant.answer(text, self.ctx)
            if reply:
                self.memory.add_message("user", text)
                self.memory.add_message("assistant", reply)
                self.emit(type="reply", text=reply)
                if self.aloud(voice):
                    self._announce(reply)
        threading.Thread(target=run, name="side-answer", daemon=True).start()
        self.listener.resume()
        return True

    def say(self, text: str):
        self.jobs.put({"kind": "say", "text": text})

    def say_progress(self, text: str):
        """One short sentence about the job I'm on, while I go on with it. Not while you are talking, and never over my answer."""
        from ..core import runtime
        text = str(text or "").strip()
        if not text or not self.butler.running:
            return
        self.butler.heard()
        self.set_state("thinking", text[:90])
        if not self._aloud_now or self.listener.mode == "record" or self.speaker.speaking or self.question or self.permissions or runtime.paused():
            return

        def go(job=self._current):
            with self._aside:
                if self.butler.running and self._current is job and self.listener.mode != "record" and not self.agent.cancel.is_set():
                    self.speaker.say(text)
        threading.Thread(target=go, name="aside", daemon=True).start()

    # ── wait / go on ──
    def pause_task(self):
        """"Wait" / "hold on": the task holds at its next safe point (between steps, inside long waits) until you
        say "go on". A command that's already running (a download, a build) keeps running meanwhile."""
        from ..core import runtime
        runtime.pause()
        self.speaker.stop()
        log.info("paused by you mid-task")
        self.set_state("asking", "Paused: say \"go on\" or \"stop\"")
        self.emit(type="reply", text="Paused. Say \"go on\" to carry on, or \"stop\" to cancel.")
        self.listener.resume()

    def resume_task(self):
        from ..core import runtime
        runtime.resume()
        log.info("carrying on")
        self.emit(type="reply", text="Carrying on.")
        self.set_state("thinking", "Carrying on")
        self.listener.resume()

    def on_barge_in(self):
        """You started talking while I was speaking: stop talking at once and listen."""
        log.info("barge-in: you spoke while I was talking")
        self.barged_at = time.time()
        self.speaker.stop()
        self.set_state("listening")

    def _worker(self):
        try:
            import comtypes
            comtypes.CoInitialize()
        except Exception:
            pass
        while True:
            job = self.jobs.get()
            self.busy = True
            follow = False
            try:
                if job["kind"] == "say":
                    self.listener.barge()       # while I talk, your voice (not mine) can interrupt
                    self.set_state("speaking")
                    self.replying = True
                    self.speaker.say(job["text"])
                elif job["kind"] == "song":
                    from .. import songs
                    self.listener.barge()
                    self.set_state("speaking")
                    self.replying = True
                    self._js(self.dot, {"type": "song"})
                    songs.perform(self, job)
                elif job["kind"] == "guest":
                    from . import guests
                    self.set_state("thinking")
                    self._with_guest = True
                    said = guests.answer(self, job["name"], job["text"])
                    self.emit(type="reply", text=said)
                    self.replying = True
                    self.listener.guest_until = max(self.listener.guest_until, time.time() + 60)      # (they may talk over me too)
                    self.listener.barge()       # (you can always interrupt)
                    self.set_state("speaking")
                    self.speaker.say(said)
                    self.listener.guest_until = max(self.listener.guest_until, time.time() + 90)      # they can answer without my name for a while
                else:
                    # the ears stay on while Angelic works, so you can stop or correct it mid-task (a spoken
                    # request leaves them in "busy" after recording: switch them back on here)
                    self._current, self._superseded = job["text"], False
                    self._chain = [*job.get("chain", []), job["text"]]
                    self.listener.resume()
                    follow = self._answer(job["text"], job["voice"], job.get("context", ""), {k: job[k] for k in ("origin", "words", "outside") if job.get(k) is not None})
            except Exception:
                log.exception("job failed")
            finally:
                from ..core import runtime
                runtime.resume()          # a "wait" never outlives the task it paused
                self._with_guest = False
                self._current = None
                self.replying = False
                self.listener.keep_open()          # whatever I just said or did, you can answer without my name
                self.leave_stealth()
                self.busy = False
            if self.listener.barging:
                continue          # you interrupted me: I'm recording what you say; that becomes the next job
            if self._superseded or not self.jobs.empty():
                self._superseded = False
                self.listener.resume()
                continue          # your correction is next: go straight to it
            if follow and float(self.hcfg.get("follow_up_seconds", 5)) > 0 and self.listener.after_reply():
                pass  # short follow-up recording (no voiceprint yet)
            else:
                if follow:
                    log.info("conversation open: keep talking, no name needed")
                self.listener.resume()
                if self.state != "error":
                    self.set_state("idle")

    def _line(self, gone: bool):
        """The internet went, or came back, in the middle of a job."""
        self.emit(type="tool", label="No internet: I'm waiting for it (or say stop)" if gone else "The internet is back: carrying on")
        if gone:
            self.emit(type="reply", text="The internet has just gone. I'll carry on as soon as it's back; what needs no internet goes on meanwhile. Say stop if you'd rather leave it.")

    def _answer(self, text: str, voice: bool, context: str = "", told: dict | None = None) -> bool:
        self._tools_open.clear()
        self.set_state("thinking")
        failed, began = False, time.time()
        self.him("feel", "asked", text=text)
        self._aloud_now = self.aloud(voice) and not text.startswith("[Angelic's own idea]")
        self.butler.begin()
        from ..net import net
        mine = object()
        self._minded = mine
        if self.router.mode == "online" and self.router.pinned != "local":
            threading.Thread(target=net.mind, args=(lambda: self._minded is mine and not self.quitting, self._line), name="line", daemon=True).start()
        try:
            reply = self.agent.handle(text, voice=voice, context=context, **(told or {}))
        except Exception as e:
            log.exception("agent failed")
            reply, failed = f"Sorry, something went wrong: {e}", True
        finally:
            self._minded = None
            self.butler.done()
        stopped = self.agent.cancel.is_set()
        self.him("job", text, time.time() - began, None if stopped else not failed and self.agent.last_status not in ("failed", "incomplete"))
        self.leave_stealth()
        b = self.agent.last_brain
        if b:
            log.info("last model used: %s (%s)", b.name, b.model)  # kept out of the chat: Angelic is one mind
        if stopped and self._superseded:
            return False          # replaced by your correction: say nothing, the next job takes over
        if text.startswith("[Angelic's own idea]") and (failed or stopped or not b or self.agent.last_status not in ("done", "")):
            log.info("my own idea came to nothing: %s", reply[:120])
            return False          # nobody asked for it, so nobody needs to hear that it failed
        if not failed and not stopped and self.router.pinned == "local" and self.router.mode == "online" and time.time() - began > 20 and time.time() - self._told_slow > 6 * 3600:
            self._told_slow = time.time()                 # they chose it, and may not know that it is why he is slow
            reply += " That took long because I'm thinking with my small offline brain, as you chose. Say \"go back to automatic\" and I'm quick again."
        self.emit(type="reply", text=reply)
        self.live.job_done(text, reply)
        if failed:
            self.set_state("error")
        if stopped:
            return False
        if self.aloud(voice):
            self.listener.barge()           # my own voice is ignored; yours interrupts me
            self.set_state("speaking")
            self.replying = True
            with self._aside:               # a remark I'm in the middle of is finished first
                self.speaker.say(reply)
        return voice and not self.agent.cancel.is_set() and not failed

    # ── reminders, alarms, timers and battery warnings (core/scheduler.py) ──
    def _start_scheduler(self):
        from ..core.scheduler import Scheduler
        self.alarm_stop = threading.Event()
        self.alarm_ringing = False
        self.alarm_at = 0.0
        self.scheduler = Scheduler(DATA / "schedule.db", on_fire=self.on_reminder, on_battery=self.on_battery)
        self.ctx.extra["scheduler"] = self.scheduler
        self.ctx.extra["hud"] = self.ctx.extra.get("hud") or self
        self.scheduler.start()

    def on_reminder(self, item: dict, missed: bool):
        from datetime import datetime
        from ..tools.productivity import windows_notification
        label = {"alarm": "Alarm", "timer": "Timer done", "reminder": "Reminder"}.get(item["kind"], "Reminder")
        late = (f" (due at {datetime.fromtimestamp(item['due']):%H:%M} while I was off or asleep)" if missed else "")
        if item["kind"] == "task":
            # a scheduled job (cron): do it now, as if you had just asked (it waits for any task that's running)
            rep = f", repeats {item['repeat']}" if item.get("repeat", "none") != "none" else ""
            log.info("scheduled task %s due: %s", item["id"], item["text"][:80])
            self.emit(type="reply", kind="task", text=f"{item['text']}{late} (task #{item['id']}{rep})")
            threading.Thread(target=windows_notification, args=("Angelic Celestial Planetary AI - Scheduled task", item["text"] + late),
                             daemon=True).start()
            self.jobs.put({"kind": "ask", "voice": not self.locked, "text": item["text"], "origin": "scheduled",
                           "context": f"[This is scheduled task #{item['id']}{rep} that the user set up earlier{late}; "
                                      "it's due now: do it, then report the result briefly.]"})
            return
        self.memory.add_message("assistant", f"[{label.lower()}] {item['text']}{late}")
        ring = item["kind"] in ("alarm", "timer") and not missed
        self.emit(type="reply", kind=item["kind"], text=f"{item['text']}{late}" +
                  ("\n\nSay or type \"stop\", or \"snooze\"." if ring else ""))
        threading.Thread(target=windows_notification, args=(f"Angelic Celestial Planetary AI - {label}", item["text"] + late),
                         daemon=True).start()
        if ring:
            threading.Thread(target=self._ring, args=(f"{label}: {item['text']}",), daemon=True).start()
        else:
            self._announce(f"{label}: {item['text']}{late}")

    def on_battery(self, level: str, percent: int, plugged: bool):
        from ..tools.productivity import windows_notification
        text = {"low": f"Battery is at {percent}%. Plug in the charger soon.",
                "critical": f"Battery is very low: {percent}%. Plug in now or save your work.",
                "full": f"Battery is full ({percent}%). You can unplug the charger."}[level]
        self.emit(type="reply", kind="battery", text=text)
        self.him("feel", "battery", level=level, percent=percent)
        threading.Thread(target=windows_notification, args=("Angelic Celestial Planetary AI - Battery", text), daemon=True).start()
        if not self.locked or level == "critical":
            self._announce(text)

    def on_heat(self, text: str, urgent: bool):
        """The laptop is hot: said once in a while, never over a locked screen unless it matters."""
        self.emit(type="reply", kind="battery", text=text)
        if not self.locked or urgent:
            self._announce(text)

    def _announce(self, text: str):
        """Say a reminder now, even in the middle of a task (my work carries on), without talking over myself."""
        if not self.busy:
            self.say(text)
            return

        def run():
            from .speak import chime
            end = time.time() + 20
            while (self.speaker.speaking or self.listener.mode in ("record", "busy")) and time.time() < end:
                time.sleep(0.2)
            chime(True)
            time.sleep(0.25)
            self.listener.barge()
            try:
                self.speaker.say(text)
            finally:
                self.listener.resume()
        threading.Thread(target=run, daemon=True).start()

    def _know_names(self):
        """The names he should recognise when they are spoken (heard.py); a name of yours that was only misheard is forgotten."""
        from .. import heard
        try:
            facts = self.memory.profile_facts()
            heard.names[:] = [n for n in dict.fromkeys([self.user] + [m[1] for _, _, t in facts for m in re.finditer(r"\bname: ([A-Z][a-z]{2,})", t)]) if n]
            for i, _, t in facts:
                m = re.fullmatch(r"Name: ([A-Z]{2,5})", t)
                if m and self.user and heard.bones(m[1]) == heard.bones(self.user):
                    self.memory.forget(i)
                    log.info("forgot a misheard name")
        except Exception:
            log.exception("names for listening")

    def mannerly(self, text: str) -> str:
        """The same words, addressed to you the way you want ("sir")."""
        if self._with_guest:                            # (said to somebody else)
            return text
        from .. import manners
        return manners.polite(text, self.title, self.user)

    def set_title(self, title: str, name: str = "") -> str:
        """"Call me ma", "call me by my name": kept until you change it."""
        from .. import manners
        self.title = title
        self._state_set("title", title)
        if name:
            self.user = self.cfg["assistant"]["user_name"] = name
            self._state_set("called", name)
        self.agent and self.agent._now.clear()
        return f"Very well. I'll call you {self.user or 'by your name'}." if title == manners.NAME else f"Very well, {title}."

    def set_accent(self, which: str) -> str:
        """"Speak British English": another voice, kept until you change it again."""
        from .. import accent
        before, self.accent = accent.of(self.speaker.voice), which
        self.speaker.set_voice(accent.VOICES[which])
        self._state_set("accent", which)
        self.agent and self.agent._now.clear()
        log.info("accent: %s", which)
        return f"{'I already speak' if before == which else 'Certainly. I now speak'} {which.capitalize()} English. How do I sound?"

    def set_voice_gender(self, gender: str) -> str:
        """"Switch to a female/male voice": switches online and offline voice right away, kept until changed again."""
        from .. import accent
        g = "female" if str(gender).lower().startswith(("f", "w", "g")) else "male"
        before = accent.GENDER
        accent.use(g)
        self.accent = self._state_get("accent") if self._state_get("accent") in accent.VOICES else accent.of(self.speaker.voice)
        self.speaker.offline_voice = accent.WINDOWS
        self.speaker.set_voice(accent.VOICES[self.accent])
        self._state_set("voice_gender", g)
        self.agent and self.agent._now.clear()
        log.info("voice_gender: %s (voice=%s, offline=%s)", g, self.speaker.voice, self.speaker.offline_voice)
        return f"{'I already use' if before == g else 'Certainly. I now use'} a {g} voice online and offline. How do I sound?"

    def _ring(self, text: str, sound: str | None = None, seconds: float | None = None, first: float = 0.0):
        """An alarm RINGS - a real, looping Windows alarm sound - and every ~20 s says what it's for, until you
        say / type stop, press Esc, or `alarm_ring_seconds` (default 3 minutes) pass. The guard's siren (`sound`) rings
        `first` seconds before any word: nobody waits for a voice from the internet."""
        import winsound
        self.alarm_stop.clear()
        self.alarm_ringing, self.alarm_at = True, time.time()
        self.leave_stealth()
        sound = Path(sound or str(self.hcfg.get("alarm_sound") or r"C:\Windows\Media\Alarm02.wav"))
        if not sound.exists():
            sound = Path(r"C:\Windows\Media\Alarm01.wav")
        end = time.time() + float(seconds or self.hcfg.get("alarm_ring_seconds", 180))

        def ring_on():
            try:
                if sound.exists():
                    winsound.PlaySound(str(sound), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP)
                else:
                    winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            except RuntimeError as e:
                log.info("alarm sound failed: %s", e)

        def ring_off():
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except RuntimeError:
                pass
        try:
            if first:
                self.speaker.stop()
                ring_on()
            self.listener.barge()      # your voice can still be heard over the alarm
            if first:
                self.alarm_stop.wait(first)
                ring_off()
            while not self.alarm_stop.is_set() and time.time() < end:
                if not self.speaker.speaking:
                    self.speaker.say(text)       # what it's for (the ring pauses while I say it)
                if self.alarm_stop.is_set():
                    break
                ring_on()
                self.alarm_stop.wait(max(0.0, min(20.0, end - time.time())))
                ring_off()
        finally:
            ring_off()
            self.alarm_ringing = False
            if not self.busy or self._current:
                self.listener.resume()
            log.info("alarm %s", "stopped" if self.alarm_stop.is_set() else "rang out")

    def silence_alarm(self) -> bool:
        if getattr(self, "alarm_ringing", False):
            self.alarm_stop.set()
            self.speaker.stop()
            return True
        return False

    def stop(self):
        if self.silence_alarm():     # Esc / "stop" while an alarm rings: just the alarm, not your task
            return
        if self.live.on:
            self.live.halt()
        try:
            from ..env import computer as pc
            pc.end()                  # the "Angelic is using your computer" sign goes away at once
        except Exception:
            pass
        from ..core import runtime
        self.speaker.stop()
        if self.agent:
            self.agent.cancel.set()
        keep = []
        while True:                   # stop means everything I was still going to do for you; only what was set for a time stays
            try:
                job = self.jobs.get_nowait()
            except queue.Empty:
                break
            if job.get("origin") == "scheduled":
                keep.append(job)
        for job in keep:
            self.jobs.put(job)
        for entry in list(self.permissions.values()):         # and an open question is a no
            entry["ev"].set()
        runtime.resume()
        self.listener.cancel()
        if not self.busy:
            eyes = sys.modules.get("angelic.tools.eyes")
            if eyes is not None and not eyes._watch.get("guard"):     # (Esc doesn't end the guard: anybody can press it)
                eyes.stop_watch()         # a long watch through the camera ends too (with its report)
            self.set_state("idle")

    def on_tool(self, name: str, args: dict):
        shown = {k: (v[:80] if isinstance(v, str) else v) for k, v in (args or {}).items()
                 if k not in ("text", "content", "code", "password")}
        log.info("tool: %s %s", name, json.dumps(shown, ensure_ascii=False)[:200])
        if name == "open_app" and args.get("name") and self.ctx.extra.get("screen"):
            self.ctx.extra["screen"].note_opened(str(args["name"]))
        if name == "power" and args.get("action") in ("restart", "shutdown", "cancel"):     # counting down: "cancel" stops it
            try:
                wait = max(10, min(3600, int(args.get("delay_seconds") or 15)))
            except (TypeError, ValueError):
                wait = 30
            self.power_until = 0 if args["action"] == "cancel" else time.time() + wait + 3
        self.butler.on_tool(name, args or {})
        label = TOOL_LABELS.get(name, "Working")
        if name in ("open_app", "close_app") and args.get("name"):
            label = f"{'Opening' if name == 'open_app' else 'Closing'} {args['name']}"
        if name in ("power", "updates") and args.get("action"):
            label = f"{label}: {str(args['action']).replace('_', ' ')}"
        try:
            self.bench.before_tool(name, args or {})      # how the files were, so the Code view can show what changed
        except Exception:
            log.exception("couldn't note the files")
        detail = self._detail(name, args or {})
        with self._dock_lock:
            self._tool_no += 1
            no = self._tool_no
            self._tools_open.setdefault(name, []).append((no, detail))
        self.emit(type="tool", label=label, name=name, id=no, detail=detail)
        self.him("on_tool", name)
        if name in self.CODE_TOOLS and name != "read_file":
            self.emit(type="code_start", id=no, title=self._code_title(name, args or {}))
        if self.hcfg.get("hide_while_working", True) and name in HIDE_TOOLS:
            self.enter_stealth()

    # ── the Code tab: Angelic's coding work, live (project files + every command and its output) ──
    CODE_TOOLS = {"code_look", "code_git", "code_project", "code_run", "install", "write_file", "edit_file", "read_file", "code_check",
                  "code_agent"}

    @staticmethod
    def _detail(name: str, args: dict) -> str:
        """What exactly an action is about, in one line (the command, the file, the address), without secrets."""
        from ..core.redact import redact
        if name in ("ask_user", "remember", "forget"):
            return ""
        what = next((str(args[k]) for k in ("command", "path", "source", "url", "query", "package", "target", "name", "project", "question", "task")
                     if isinstance(args.get(k), (str, int)) and str(args[k]).strip()), "")
        act = str(args.get("action") or "")
        line = f"{act.replace('_', ' ')} {what}".strip() if act and name not in ("open_app", "close_app") else what
        return redact(re.sub(r"\s+", " ", line))[:180]

    @staticmethod
    def _code_title(name: str, args: dict) -> str:
        if name in ("write_file", "edit_file", "read_file"):
            return f"{name.replace('_', ' ')}: {Path(str(args.get('path', ''))).name}"
        if name == "code_run":
            return f"$ {args.get('command', '')}"[:200]
        if name == "install":
            return f"install {args.get('package', '')} ({args.get('manager', '')})"
        what = {"code_project": "project", "code_check": "checks", "code_agent": "coding"}.get(name, name)
        return " ".join(str(x) for x in (what, args.get("action"), args.get("name") or args.get("project")) if x)[:200]

    def on_tool_done(self, name: str, args: dict, out: str):
        from ..core.redact import redact
        args, out = args or {}, str(out)
        ok = not re.match(r"\W*(error|refused|not run|failed|the user said no)", out, re.I)
        detail = self._detail(name, args)
        with self._dock_lock:
            waiting = self._tools_open.get(name) or []     # lookups run side by side and end in any order
            mine = next((w for w in waiting if w[1] == detail), waiting[-1] if waiting else None)
            if mine:
                waiting.remove(mine)
        no = mine[0] if mine else 0                        # (refused before it began: there's no row to finish)
        self.emit(type="tool_done", id=no, name=name, ok=ok, label=TOOL_LABELS.get(name, "Working"), detail=detail,
                  out=redact(out[:1500]) if name not in ("ask_user", "recall", "remember") else "")
        if name not in self.CODE_TOOLS:
            return
        proj = self.ctx.extra.get("last_project") or ""
        self.emit(type="code", id=no, title=self._code_title(name, args), out=out[-4000:], project=proj, files=self.project_files(proj), ok=ok)

    @staticmethod
    def project_files(proj: str) -> list[str]:
        from .workbench import walk
        root = Path(proj) if proj else None
        return walk(root, 80)[0] if root and root.is_dir() else []

    def open_in_vscode(self, project) -> dict:
        from ..tools.coding import code_project
        from .workbench import Outside, root_of
        try:
            said = code_project(self.ctx, "open", root_of(project).name)
        except (Outside, OSError) as e:
            return {"ok": False, "error": str(e)}
        return {"ok": not said.startswith("Error"), "error": said}

    def preview_in_browser(self, url) -> dict:
        """The project's page in Angelic's own browser, next to the code. Only a site running on this laptop."""
        url = local_link(url)
        if not url:
            return {"ok": False, "error": "Only a page running on this laptop (localhost) opens here."}

        def go():
            try:
                from ..browser_pane import get_browser
                get_browser().open(url)
            except Exception:
                log.exception("couldn't open the preview")
        threading.Thread(target=go, name="preview", daemon=True).start()
        return {"ok": True}

    def past_messages(self, limit: int = 40) -> list[dict]:
        """The end of the last conversation, for "Show earlier messages"."""
        from ..agent import HISTORY_NOTE           # (what Angelic noted for itself under a reply isn't part of it)
        rows = [m for m in self.memory.recent_messages(limit) if str(m.get("content") or "").strip()]
        return [{"role": "you" if m["role"] == "user" else "angelic", "text": HISTORY_NOTE.sub("", str(m["content"]))[:6000]} for m in rows]

    # ── permissions (buttons in the panel, or say yes/no) ──
    def request_permission(self, question: str, cancel: threading.Event | None = None, by_voice: bool | None = None) -> bool:
        from .speak import clean_for_speech
        cancel = cancel or (self.agent.cancel if self.agent else threading.Event())       # "stop" while the question is up counts as no
        pid = uuid.uuid4().hex[:10]
        entry = {"ev": threading.Event(), "ok": False, "question": question, "shown_at": time.monotonic()}
        self.permissions[pid] = entry
        was_open = self.panel_open
        if self.stealth:
            self.stealth = False
            self.update_dot()
            restealth = True
        else:
            restealth = False
        self.show_panel(focus=self._hands_free())
        self.set_state("asking")
        self.emit(type="permission", id=pid, question=question)
        by_voice = bool(self.agent and self.agent.voice) if by_voice is None else by_voice
        if by_voice:
            spoken = clean_for_speech(question.split("--- code ---")[0], limit=200)
            self.speaker.say(f"{spoken} Say yes or no.")
            if not entry["ev"].is_set():
                self.voice_perm = pid
                self.listener.begin(follow_up=True)
        end = time.time() + 180
        answered = False
        while time.time() < end:   # "stop" while the question is up counts as no
            if entry["ev"].wait(0.25):
                answered = True
                break
            if cancel.is_set():
                break
        self.voice_perm = None
        self.listener.cancel()
        self.permissions.pop(pid, None)
        self.emit(type="permission_done", id=pid)
        if by_voice and not was_open:
            self.hide_panel()
        if restealth:
            self.enter_stealth()
        self.set_state("thinking")
        return answered and entry["ok"]

    def ask_panel(self, question: str) -> bool:
        """The same yes/no card for a command you typed in the Code view's terminal. No voice, and Angelic's own work isn't touched."""
        pid = uuid.uuid4().hex[:10]
        entry = {"ev": threading.Event(), "ok": False, "question": question, "shown_at": time.monotonic()}
        self.permissions[pid] = entry
        self.emit_sure(type="permission", id=pid, question=question)
        answered = entry["ev"].wait(180)
        self.permissions.pop(pid, None)
        self.emit_sure(type="permission_done", id=pid)
        return answered and entry["ok"]

    def answer_permission(self, pid: str, ok: bool, by: str = "?"):
        entry = self.permissions.get(pid)
        if entry:
            if ok and by == "the panel" and time.monotonic() - entry.get("shown_at", 0.0) < 0.75:
                log.warning("ignored instant panel approval (<750ms) for permission %s", pid)
                return
            log.info("permission %s in %s: %s", "ALLOWED" if ok else "denied", by, entry["question"][:120].replace("\n", " "))
            entry["ok"] = ok
            entry["ev"].set()

    # ── API keys ──
    def key_rows(self) -> list[dict]:
        from ..providers import ALL, SPOKEN_OF
        known = {b.get("api_key_env") for b in self.cfg["brains"]}       # those in use; all others are connected in the setup, where their model is chosen too
        return [{"env": p["env"], "label": f"{p['name']} ({', '.join(SPOKEN_OF[g].lower() for g in p['gives'])})", "url": p["url"], "has_key": bool(os.getenv(p["env"]))}
                for p in ALL if p["env"] in known or p["id"] in ("fish", "hf") or os.getenv(p["env"])]

    @staticmethod
    def _tray_picture():
        from . import winutil
        try:
            from PIL import Image
            return Image.open(WEB / "angelic.ico").ico.getimage((32, 32))
        except Exception:
            return winutil.make_icon(64)

    def open_wizard(self):
        """The first setup again (wizard.py): it closes me, and starts me with what was chosen."""
        if self.busy:
            self.say("I'm in the middle of a job. Ask me again when it's done.")
            return
        subprocess.Popen([sys.executable, "-m", "angelic.wizard", "--again"], cwd=str(ROOT), creationflags=0x00000008 | 0x00000200, close_fds=True)
        self.quit()

    def open_setup(self):
        self.show_panel(focus=True)
        self.emit(type="setup", brains=self.key_rows())

    def save_keys(self, keys: dict) -> str:
        from ..brains import build_brains, build_helpers, build_reserves
        allowed = {r["env"] for r in self.key_rows()}
        with self._keys_lock:
            changed: dict[str, str | None] = {}
            for k, v in keys.items():
                if k not in allowed:
                    continue
                if v is None:                       # the "Remove" button
                    if os.environ.get(k):
                        changed[k] = None
                    continue
                if not isinstance(v, str):
                    continue
                v = v.strip().strip('"').strip("'")
                if not v or len(v) > 300 or any(c.isspace() for c in v):
                    continue
                changed[k] = v
            if not changed:
                return "Those didn't look like keys. Nothing saved."
            from ..config import save_keys
            save_keys(changed)                       # encrypted (config.py)
        log.info("changed %d API key(s)", len(changed))
        from . import fish
        from .. import services
        fish.wake()
        services.wake()
        reserves = build_reserves(self.cfg) if self.cfg.get("reserve_helpers", True) else []
        self.router.brains = build_brains(self.cfg) + reserves
        self.ctx.extra["helpers"].brains = build_helpers(self.cfg)
        self.watcher.refresh_all(self.router.brains)
        envs = {b["name"]: b.get("api_key_env") for b in self.cfg["brains"]}
        said = [f"{str(k).replace('_API_KEY', '').replace('_', ' ').title()}: key removed" for k, v in keys.items() if v is None and k in allowed]
        for b in self.router.brains:                    # one real request with each new key
            if b.api_key and b.name in envs and keys.get(envs[b.name]):
                said.append(self.watcher.check_key(b))
        if keys.get("FISH_API_KEY"):
            said.append("Fish Audio: works" if fish.make("Hello.", "british") else f"Fish Audio: {fish.resting() or 'no voice answered'}")
        trouble = self.router.key_trouble()
        return ". ".join(said or ["Saved"]) + "." + (f" {trouble}" if trouble else "")

    # ── greetings (spoken only; the dot just glows) ──
    def _asked_quiet(self) -> bool:
        mind = self.ctx.extra.get("initiative")
        return bool(mind and time.time() < mind.quiet_until)

    def greet(self, kind: str):
        if self._asked_quiet():
            return
        hour = datetime.datetime.now().hour
        part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
        who = f", {self.user}" if self.user else ""

        def run():
            extra = ""
            if kind == "start" and self._unfinished:
                extra = f" I still have an unfinished job: {self._unfinished[:80]}. Say continue to pick it up."
            self.dress()
            wish = self.wish()
            text = (f"{wish or f'Good {part}'}{who}. {self.short} is online.{extra}" if kind == "start"
                    else f"{f'{wish}{who}. ' if wish else ''}Welcome back{'' if wish else who}.{extra}")
            mine = self.ctx.extra.get("initiative")
            said = (mine.greeting("they just started the laptop" if kind == "start" else "they just came back to the laptop", text)
                    if mine and self.router.mode == "online" else text)
            self.say(f"{wish}{who}! {said}" if wish and wish.lower() not in said.lower() else said)
        threading.Thread(target=run, daemon=True).start()

    # ── background watchers ──
    def _save_dot_position(self, rect):
        self._state_set("dot", list(rect[:2]))

    @staticmethod
    def _state_get(key, default=None):
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8")).get(key, default)
        except (OSError, ValueError, AttributeError):
            return default

    _state_lock = threading.Lock()

    @classmethod
    def _state_set(cls, key, value):
        with cls._state_lock:
            try:
                try:
                    state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    state = {}
                state[key] = value
                tmp = STATE_FILE.with_suffix(".tmp")
                tmp.write_text(json.dumps(state), encoding="utf-8")
                os.replace(tmp, STATE_FILE)
            except OSError:
                pass

    def _watch(self):
        from . import winutil
        dead, seen_alive, day_at = 0, False, 0.0
        while True:
            time.sleep(1.5)
            if time.time() > day_at or self.show_look and time.time() > self.show_look[1]:
                day_at = time.time() + 20
                try:
                    self._feast()
                except Exception:
                    log.exception("special days")
            if self.taskbar and self.taskbar.orange and (not (self.question or self.permissions) or winutil.foreground() == self.hwnd_panel):
                self.taskbar.calm()
            # watchdog: if the display engine died (e.g. something closed all "Edge" processes), restart
            alive = self._display_alive()
            seen_alive |= alive
            dead = 0 if alive else dead + 1
            if seen_alive and dead >= 3:
                self.restart("the display engine (WebView2) stopped")
            try:
                locked = winutil.is_locked()
            except Exception:
                locked = self.locked
            if locked and not self.locked:
                self.locked, self.locked_since = True, time.time()
                log.info("screen locked")
                self.hide_panel(instant=True)
                self.update_dot()
            elif not locked and self.locked:
                self.locked = False
                away = time.time() - self.locked_since
                log.info("screen unlocked after %.0fs", away)
                self.update_dot()
                if self.hcfg.get("greet_on_unlock", True) and away >= float(self.hcfg.get("greet_after_minutes", 2)) * 60:
                    self.greet("unlock")
            if self.hcfg.get("hide_in_fullscreen", True) and not self.locked:
                try:
                    fs = winutil.fullscreen_app_in_front(ignore=(self.hwnd_dot, self.hwnd_panel, self.home.hwnd))
                except Exception:
                    fs = False
                if fs != self.fullscreen:
                    self.fullscreen = fs
                    self.update_dot()
            # step aside while you're typing/clicking in another app (comes back when you pause,
            # or when the mouse comes near it so you can click it)
            if self.hcfg.get("hide_while_you_work", True) and self.face_anchor and not self.locked:
                try:
                    idle = winutil.idle_seconds()
                    mx, my = winutil.cursor_pos()
                    ax, ay = self.face_anchor
                    near = abs(mx - (ax - DOT // 2)) < 240 and abs(my - (ay - DOT // 2)) < 240
                    mine = winutil.foreground() in (self.hwnd_dot, self.hwnd_panel, self.home.hwnd or -1)
                    busy = (idle < float(self.hcfg.get("you_idle_seconds", 10)) and not near and not mine
                            and not self.centered)
                except Exception:
                    busy = False
                if busy != self.user_busy:
                    self.user_busy = busy
                    self.update_dot()
            # an app is open: he keeps out of sight, and a visit of his ends by itself
            if not self.locked:
                try:
                    is_open = bool(winutil.open_app_windows(ignore=(self.hwnd_dot, self.hwnd_panel, self.home.hwnd or 0)))
                except Exception:
                    is_open = self.apps_open
                if is_open != self.apps_open:
                    self.apps_open = is_open
                    self.update_dot()
                elif self.is_man() and self._he_shows() != self.character.body.wanted:
                    self.update_dot()
            # nothing open on screen, or you've been away a while: the face moves to the centre
            if self.hcfg.get("center_when_free", True) and self.face_anchor:
                try:
                    clear = not self.apps_open
                    away = not self.hcfg.get("only_when_curious", True) and winutil.idle_seconds() >= float(self.hcfg.get("center_after_idle_minutes", 3)) * 60
                    centered = (clear or away) and not self.locked and not self.fullscreen and not self.home.shown
                except Exception:
                    centered = False
                if centered != self.centered:
                    self.centered = centered
                    if centered:
                        self.user_busy = False
                    self.update_dot()
            # you dragged the small face somewhere else: remember the spot
            if self.dot_shown and not self.face_big:
                rect = winutil.get_rect(self.hwnd_dot)
                if self._face_rect and rect != self._face_rect and rect[2] - rect[0] == DOT:
                    self.face_anchor = (rect[2], rect[3])
                    self._face_rect = rect
                    self._save_dot_position(rect)

    def _read_along(self):
        eyes = self.ctx.extra.get("observer")
        if eyes is not None:
            self.emit(type="reply", text=eyes.switch(not eyes.on))

    def _camera_off(self):
        eyes = sys.modules.get("angelic.tools.eyes")
        if eyes is not None:
            eyes.stop_watch()

    def _start_tray(self):
        import pystray
        from pystray import Menu, MenuItem as Item


        def toggle_dot():
            self.user_hid_dot = not self.user_hid_dot
            self.update_dot()

        menu = Menu(
            Item(f"Open {self.short} (type)", lambda: self.show_panel(focus=True), default=True),
            Item("Talk now", self.start_listening),
            Menu.SEPARATOR,
            Item(f'Listen for "{self.short}"', lambda: self.set_ears(not self.listener.wake_enabled),
                 checked=lambda item: self.listener.wake_enabled),
            Item("Live mode (sees the screen, acts at once)", lambda: self._live_word("stop live" if self.live.on else "go live", False), checked=lambda item: self.live.on),
            Item("Read along on the screen", lambda: self._read_along(), checked=lambda item: bool(getattr(self.ctx.extra.get("observer"), "on", False))),
            Item("Stop the camera", lambda: self._camera_off()),
            Item(f"Show {self.short}", toggle_dot, checked=lambda item: not self.user_hid_dot),
            Item("As the angel", lambda: self.him("heard", "turn into the orb" if self.is_man() else "turn into the angel"),
                 checked=lambda item: self.is_man()),
            Item("Connect / change API keys", self.open_setup),
            Item("Set me up again (name, voice, brains, privacy)", self.open_wizard),
            Item("Open settings file", lambda: os.startfile(ROOT / "config.yaml")),
            Item(f"Open {self.short}'s folder", lambda: os.startfile(ROOT)),
            Menu.SEPARATOR,
            Item(f"Quit {self.short}", self.quit),
        )
        self.tray = pystray.Icon("angelic-ai", self._tray_picture(), self.name, menu)
        self.tray.run_detached()

    def quit(self):
        log.info("quitting")
        self.quitting = True
        end_for_sure(8.0)
        threading.Timer(4.0, lambda: os._exit(0)).start()      # whatever hangs below, it does close
        try:
            from .. import guard
            eyes = sys.modules.get("angelic.tools.eyes")
            if eyes is not None:
                eyes.stop_watch()
            guard.remember(None)                               # closed by you: the camera stays off when I start again
        except Exception:
            log.exception("ending the guard")
        try:
            self.home.show_taskbar()
        except Exception:
            log.exception("taskbar")
        try:
            if self.agent is not None:
                self.agent.cancel.set()
        except Exception:
            pass
        self.speaker.stop()
        try:
            self.live.end("quitting")
        except Exception:
            log.exception("ending live mode")
        try:
            self.listener.set_wake(False)
            if hasattr(self.listener, "stop"):
                self.listener.stop()
        except Exception:
            pass
        try:
            eyes_live = self.ctx.extra.get("eyes_live")
            if eyes_live is not None:
                eyes_live.enabled = False
        except Exception:
            pass
        try:
            if getattr(self, "scheduler", None) is not None:
                self.scheduler.close()
        except Exception:
            pass
        try:
            mind = self.ctx.extra.get("initiative")
            if mind is not None and hasattr(mind, "day") and hasattr(mind.day, "save"):
                mind.day.save()
        except Exception:
            pass
        try:
            from .. import cooling
            cooling.normal()
        except Exception:
            pass
        try:
            from ..browser_pane import current_browser
            b = current_browser()
            if b is not None:
                b.close()
        except Exception:
            pass
        self.him("save")
        try:
            if self.character is not None and getattr(self.character, "body", None) is not None:
                self.character.body.stop()
        except Exception:
            pass
        try:
            if self.agent is not None and getattr(self.agent, "db", None) is not None:
                self.agent.db.close()
        except Exception:
            pass
        try:
            self.memory.close()
        except Exception:
            log.exception("closing the memory")
        try:
            self.bench.close()        # commands started in the Code view's terminal
        except Exception:
            pass
        try:
            self.router.local.stop()
        except Exception:
            pass
        try:
            from ..env import computer as pc
            pc.shutdown()             # closes the on-screen overlay process
        except Exception:
            pass
        try:
            (DATA / "control.token").unlink(missing_ok=True)
        except OSError:
            pass
        try:
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        for w in (self.panel, self.dot):
            try:
                w.destroy()
            except Exception:
                pass
        threading.Timer(1.0, lambda: os._exit(0)).start()

    # ── start-up (runs once the windows exist) ──
    def _dot_home(self) -> tuple[int, int]:
        from . import winutil
        wl, wt, wr, wb = winutil.work_area()
        try:
            x, y = json.loads(STATE_FILE.read_text(encoding="utf-8"))["dot"]
            if wl <= x <= wr - DOT and wt <= y <= wb - DOT:
                return int(x), int(y)
        except Exception:
            pass
        return wr - DOT - 10, wb - DOT - 10

    def on_start(self):
        from .. import laptop
        from ..agent import Agent
        from ..skills import load_skills
        from ..tools import load_builtin_tools
        from .. import browser_pane
        from . import winutil

        browser_pane.set_host(self)   # Angelic's browser opens inside this chat panel
        for w in (self.dot, self.panel):
            loaded = getattr(w.events, "loaded", None)
            if loaded is not None and hasattr(loaded, "wait"):
                loaded.wait(20)
        self.hwnd_dot = winutil.find_window(DOT_TITLE)
        self.hwnd_panel = winutil.find_window(PANEL_TITLE)
        log.info("window handles: dot %s, panel %s", self.hwnd_dot, self.hwnd_panel)
        for h in (self.hwnd_dot, self.hwnd_panel):
            if h:
                winutil.make_tool_window(h)  # (hides it too: pywebview shows transparent windows on load; we decide when)
        self.taskbar = winutil.TaskbarButton(self.name, WEB / "angelic.ico", self.toggle_panel)
        time.sleep(0.3)
        if self.hwnd_dot:
            x, y = self._dot_home()
            self.face_anchor = (x + DOT, y + DOT)
            winutil.set_rect(self.hwnd_dot, x, y, DOT, DOT)
            self._face_rect = winutil.get_rect(self.hwnd_dot)
        load_builtin_tools()
        load_skills(SKILLS, self.notice)
        laptop.get_profile()
        self.agent = Agent(self.cfg, self.router, self.memory, self.ctx, self.watcher)
        self.ctx.extra["ask_user"] = self.ask_user
        self.ctx.extra["handoff"] = self.handoff
        self.ctx.extra["on_plan"] = self.show_plan
        interrupted = self.agent.db.mark_interrupted()   # tasks cut off by the last shutdown / crash
        self._unfinished = interrupted[0]["request"].split("\n")[0] if interrupted else ""
        try:
            self._start_scheduler()
        except Exception:
            log.exception("reminders unavailable")
        threading.Thread(target=self._worker, name="worker", daemon=True).start()
        try:
            self.hotkey_ok = winutil.start_hotkey(self.hotkey_text, self.on_hotkey)
        except ValueError as e:
            log.error("%s", e)
        if not self.hotkey_ok:
            log.warning("hotkey %s unavailable", self.hotkey_text)
        try:
            self._start_tray()
        except Exception:
            log.exception("tray icon failed")
        self.locked = winutil.is_locked()
        self.update_dot()
        threading.Thread(target=self._watch, name="watch", daemon=True).start()
        self.listener.start()
        if self._state_get("home_screen"):               # you had asked for it: it is there again after a restart
            def again():
                try:
                    self.home.on()
                except Exception:
                    log.exception("home screen")
            threading.Thread(target=again, name="homescreen on", daemon=True).start()
        else:
            self.home.show_taskbar()                     # (he was cut off while he was the home screen)
        try:
            from ..initiative import Initiative
            self.initiative = Initiative(self)          # notices things and speaks up by itself
            self.ctx.extra["initiative"] = self.initiative
            self.initiative.start()
        except Exception:
            log.exception("initiative unavailable")
        try:
            from ..caretaker import Caretaker
            from ..observer import Observer
            self.ctx.extra["observer"] = Observer(self)      # reads along on the screen
            self.ctx.extra["observer"].start()
            self.ctx.extra["care"] = Caretaker(self)         # looks after the laptop
            self.ctx.extra["care"].start()
            from .. import cooling
            cooling.watch.tell = self.on_heat
            cooling.watch.start()
        except Exception:
            log.exception("reading along / looking after the laptop unavailable")
        try:
            self._start_character()
        except Exception:
            log.exception("character unavailable: the orb stays")
        from .. import guard
        if guard.left() > 60:                       # I was on guard when I stopped
            by_myself = guard.restarted_by_myself()

            def back():
                from ..tools import eyes
                if not by_myself:                   # (a crash, or the laptop went off: the camera only goes on again with your yes)
                    time.sleep(6)
                    self.show_panel(focus=False)
                    if not self.ask_panel(f"I was guarding this laptop when I stopped. Shall I switch the camera on again and guard until {time.strftime('%H:%M', time.localtime(time.time() + guard.left()))}?"):
                        guard.remember(None)
                        return
                    if guard.left() < 30:           # (the time ran out while the question stood there)
                        return
                log.info("back on guard: %s", eyes.guard(self.ctx, guard.left(), again=True)[:80])
            threading.Thread(target=back, name="guard-again", daemon=True).start()
        self.watcher.refresh_all(self.router.brains)
        threading.Thread(target=self._warm_offline, name="local-warm", daemon=True).start()
        self.config_changed()
        log.info("ready; brains: %s", [(b.name, b.model, b.state()) for b in self.router.brains])
        if not self.router.usable():
            self.open_setup()
        elif self.hcfg.get("greet_on_start", True) and not self.locked:
            self.greet("start")
        if interrupted:
            self.offer_resume(interrupted[0])

    def _warm_offline(self):
        """Once after an update: let the offline brain read its instructions while nobody is using the laptop, so the
        first offline answer doesn't take a minute."""
        local = self.router.local
        if not local.installed:
            return
        from ..net import net
        net.on_gone.append(lambda: self.busy or local.preload(self.agent.system_prompt(local.brain, ""), self.agent.local_kit()))
        system, kit = self.agent.system_prompt(local.brain, ""), self.agent.local_kit()
        while not self.quitting and not local.is_warm(system, kit):
            time.sleep(60)
            from . import winutil
            if self.busy or local.running or winutil.idle_seconds() < 90:
                continue
            try:
                with local._lock:
                    local.start()
                    local.prepare(system, kit)
                    local.stop()
            except Exception as e:
                log.info("offline brain not prepared yet: %s", e)
                time.sleep(600)

    # ── orchestration in the panel: the plan, questions, resuming ──
    def show_plan(self):
        db, tid = self.agent.db, self.ctx.extra.get("task_id")
        steps = db.steps(tid) if tid else []
        if not steps:
            return
        t = db.task(tid) or {}
        self.emit(type="plan", id=tid, status=t.get("status", ""), verified=t.get("verified", ""),
                  steps=[{"idx": s["idx"], "text": s["text"], "status": s["status"], "note": s["note"]}
                         for s in steps])

    def offer_resume(self, task: dict):
        steps = self.agent.db.steps(task["id"])
        done = sum(1 for s in steps if s["status"] == "done")
        progress = f" ({done} of {len(steps)} steps done)" if steps else ""
        self.emit(type="resume", id=task["id"], request=task["request"][:300], progress=progress)
        log.info("offered to resume task %s", task["id"])

    def dismiss_task(self, tid: int):
        t = self.agent.db.task(int(tid))
        if t and t["status"] in ("interrupted", "paused", "cancelled", "incomplete", "failed"):
            self.agent.db.set_task(int(tid), status="dismissed")

    def ask_user(self, question: str, choices: list[str]) -> str | None:
        """Show a question (and say it, for a spoken request) and wait for the answer: typed, clicked or spoken.
        Returns the answer, "" if none came in time, or None if you stopped the task."""
        qid = uuid.uuid4().hex[:10]
        entry = {"id": qid, "ev": threading.Event(), "answer": "", "question": question, "choices": choices}
        self.question = entry
        restealth = self.stealth
        if self.stealth:
            self.stealth = False
            self.update_dot()
        self.show_panel(focus=self._hands_free())
        self.set_state("asking", "Question for you")
        self.emit(type="question", id=qid, question=question, choices=choices)
        self.memory.add_message("assistant", f"[asked] {question}")
        by_voice = bool(self.agent and self.agent.voice)
        if by_voice:
            from .speak import clean_for_speech
            self.speaker.say(clean_for_speech(question, limit=240))
            if not entry["ev"].is_set():
                self.listener.begin(follow_up=True)
        end = time.time() + float(self.hcfg.get("question_timeout", 600))
        stopped = False
        while time.time() < end:
            if entry["ev"].wait(0.25):
                break
            if self.agent and self.agent.cancel.is_set():
                stopped = True
                break
        self.question = None
        self.emit(type="question_done", id=qid)
        if restealth:
            self.enter_stealth()
        self.set_state("thinking")
        return None if stopped else entry["answer"]

    def handoff(self, message: str, done, timeout: float = 300.0) -> str:
        """Hand a step to the user (a CAPTCHA, a sign-in): show and say it, then wait until done() is true, they
        answer Done / Skip, the time runs out, or they stop the task. Returns 'done', 'skipped', 'timeout' or
        'stopped'."""
        qid = uuid.uuid4().hex[:10]
        entry = {"id": qid, "ev": threading.Event(), "answer": "", "question": message, "choices": ["Done", "Skip"]}
        self.question = entry
        self.show_panel(focus=False)
        self.set_state("asking", "Your turn")
        self.emit(type="question", id=qid, question=message, choices=["Done", "Skip"])
        self.memory.add_message("assistant", f"[handed to you] {message}")
        from .speak import clean_for_speech
        self.speaker.say(clean_for_speech(message, limit=240))
        end, result, n = time.time() + timeout, "timeout", 0
        while time.time() < end:
            if entry["ev"].wait(0.5):
                said = _NOT_A_NO.sub(" ", entry["answer"])
                finished = re.search(r"(?<!not )(?<!n't )\b(done|finished|signed in|logged in)\b", said, re.I)
                result = "skipped" if not finished and re.search(r"\b(skip|no|not|cancel|can'?t)\b", said, re.I) else "done"
                break
            if self.agent and self.agent.cancel.is_set():
                result = "stopped"
                break
            n += 1
            if n % 4 == 0:
                try:
                    if done():
                        result = "done"
                        break
                except Exception as e:
                    log.debug("handoff check failed: %s", e)
        self.question = None
        self.emit(type="question_done", id=qid)
        self.set_state("thinking")
        return result

    def answer_question(self, text: str):
        q = self.question
        if q:
            q["answer"] = text
            q["ev"].set()
            self.memory.add_message("user", text)


# ── process plumbing ──
class CleanLog:
    """A file for crash texts, without keys, passwords or card numbers. Written line by line, with 1 MB rotation."""

    def __init__(self, path: Path, max_bytes: int = 1_000_000):
        self._path, self._max = Path(path), max_bytes
        self._f, self._part, self._lock = open(self._path, "a", encoding="utf-8"), "", threading.Lock()

    def _rotate_if_needed(self):
        try:
            if self._f.tell() > self._max:
                self._f.close()
                bak = self._path.with_name(self._path.name + ".1")
                if bak.exists():
                    bak.unlink(missing_ok=True)
                os.replace(self._path, bak)
                self._f = open(self._path, "a", encoding="utf-8")
        except OSError:
            pass

    def write(self, text: str) -> int:
        from ..core.redact import redact
        with self._lock:
            lines = (self._part + text).split("\n")
            self._part = lines.pop()
            if len(self._part) > 65536:
                lines, self._part = [*lines, self._part], ""
            if lines:
                try:
                    clean = redact("\n".join(lines))
                except Exception:
                    clean = "[an error text that couldn't be cleaned: not kept]"
                self._f.write(clean + "\n")
                self._f.flush()
                self._rotate_if_needed()
        return len(text)

    def flush(self):
        self._f.flush()

    def fileno(self) -> int:
        return self._f.fileno()

    def isatty(self) -> bool:
        return False


def setup_logging():
    DATA.mkdir(parents=True, exist_ok=True)
    try:
        from ..initiative import clean_logs
        clean_logs()
    except Exception:
        pass
    handler = RotatingFileHandler(DATA / "hud.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    from ..core.redact import RedactingFilter
    handler.addFilter(RedactingFilter())   # no key, password or card number is ever written to the log
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = CleanLog(DATA / "hud_errors.log")


def claim_single_instance():
    """Return a listening socket if we're the only Angelic; otherwise open the running one and return None. One that
    is just closing (a restart) doesn't count: wait for it to be gone."""
    deadline = time.time() + 20
    while True:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1)
            s.bind(("127.0.0.1", PORT))
            s.listen(4)
            return s
        except OSError:
            s.close()
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=2) as c:
                c.sendall(b"show")
                c.shutdown(socket.SHUT_WR)
                if c.recv(16) == b"ok":
                    return None
        except OSError:
            pass
        if time.time() > deadline:
            return None
        time.sleep(0.5)


def _feed_wav(hud: Hud, path: str):
    import wave

    import numpy as np
    from .listen import FRAME
    with wave.open(path, "rb") as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    silence = np.zeros(FRAME * 12, dtype=np.int16)
    audio = np.concatenate([audio, silence])
    hud.listener.test_feed, hud.fed_at = True, time.time() + len(audio) / 16000
    try:
        for i in range(0, len(audio) - FRAME + 1, FRAME):
            hud.listener.q.put(audio[i:i + FRAME].copy())
            time.sleep(FRAME / 16000)
    finally:
        hud.listener.test_feed = False


def new_token() -> bytes:
    """The control socket's secret for this run, in a file only this Windows account can read. Any program can reach the port,
    and so can a web page; without this they could give me orders."""
    token = secrets.token_hex(16)
    p = DATA / "control.token"
    try:
        tmp = p.with_suffix(".token.tmp")
        tmp.write_text(token, encoding="ascii")
        os.replace(tmp, p)
    except OSError:
        p.unlink(missing_ok=True)
        log.exception("couldn't write control.token: the control socket only answers \"show\" this time")
    return token.encode()


def read_command(conn: socket.socket, token: bytes) -> bytes | None:
    """One line: "<token> <command>". Only the bare "show" (a second start of the app) needs no token. None: ignore it."""
    got, end = b"", time.monotonic() + 3          # in all, so a slow or silent program can't hold the line
    while b"\n" not in got and len(got) < 65536:
        left = end - time.monotonic()
        if left <= 0:
            return None
        conn.settimeout(left)
        try:
            part = conn.recv(65536 - len(got))
        except OSError:
            return None
        if not part:
            break
        got += part
    if b" HTTP/1." in got:                         # a web page trying its luck
        return None
    cmd = got.split(b"\n", 1)[0].strip()
    if cmd == b"show":
        return cmd
    secret, _, rest = cmd.partition(b" ")
    if not hmac.compare_digest(secret, token) or not rest.strip():
        if cmd:
            log.warning("ignored a program on the control socket that didn't know the token")
        return None
    conn.settimeout(10)                            # for the reply
    return rest.strip()


def serve_instance_requests(server: socket.socket, hud: Hud, token: bytes):
    from concurrent.futures import ThreadPoolExecutor
    last_show = [0.0]

    def handle(conn: socket.socket):
        try:
            with conn:
                cmd = read_command(conn, token)
                if cmd is None or not hud.hwnd_panel:
                    return
                if cmd.startswith(b"ask "):  # local automation: same as typing in the panel
                    text = cmd[4:].decode("utf-8", "replace").strip()
                    if text:
                        hud.show_panel(focus=False)
                        hud.emit(type="you", text=text)
                        hud.submit(text, voice=False, remote=True)
                elif cmd.startswith(b"hear ") and hud.hcfg.get("debug_listen"):
                    wav = Path(cmd[5:].decode("utf-8", "replace").strip()).resolve()
                    if wav.suffix.lower() == ".wav" and wav.is_file():
                        threading.Thread(target=_feed_wav, args=(hud, str(wav)), daemon=True).start()
                elif cmd == b"status":
                    li = hud.listener
                    conn.sendall(json.dumps({
                        "state": hud.state, "busy": hud.busy, "locked": hud.locked, "stealth": hud.stealth,
                        "dot_shown": hud.dot_shown, "panel_open": hud.panel_open, "listen_mode": li.mode, "wake_ready": li.wake_ready,
                        "mic_ok": li.mic_ok, "trigger_loaded": li._trigger is not None,
                        "wake_allowed": hud.wake_allowed(), "noise": round(li.noise, 5),
                        "ears": {k: round(v, 4) if isinstance(v, float) else v for k, v in li.stats.items()},
                        "listen_log_level": logging.getLogger("angelic.listen").level,
                        "queued_jobs": hud.jobs.qsize(), "speaking": getattr(hud.speaker, "speaking", None),
                        "brains": [(b.name, b.model, b.state()) for b in hud.router.brains],
                        "mode": hud.router.mode, "offline_brain": hud.router.local.state(), "live": hud.live.status(),
                    }).encode())
                elif cmd in (b"pretend offline", b"pretend spent", b"pretend off"):   # testing the offline brain
                    from ..net import net
                    net.forced = False if cmd.endswith(b"offline") else None
                    if cmd.endswith(b"off") and net.state is False:      # the way back is the real one
                        net.state = None
                        net._set(False)
                    hud.router.pretend_spent = cmd.endswith(b"spent")
                elif cmd == b"question":   # the clarifying question waiting for an answer, if any (testing)
                    q = hud.question
                    conn.sendall(json.dumps({"id": q["id"], "question": q["question"]} if q else None).encode())
                elif cmd == b"pending":   # the approval questions waiting for an answer (testing)
                    conn.sendall(json.dumps([{"id": k, "question": v.get("question", "")}
                                             for k, v in list(hud.permissions.items())]).encode())
                elif cmd == b"answer no":   # same as the Deny button. There is no "yes" here: only you can allow something
                    for pid in list(hud.permissions):
                        hud.answer_permission(pid, False, "the control socket")
                elif cmd == b"stop":   # same as Esc / saying "stop"
                    hud.stop()
                elif cmd.startswith(b"tasks"):   # recent tasks with their recorded actions (testing)
                    db = hud.ctx.extra.get("taskdb")
                    parts = cmd.split()
                    try:
                        n = max(1, min(50, int(parts[1]))) if len(parts) > 1 else 3
                    except ValueError:
                        n = 3
                    rows = []
                    for t in (db.recent_tasks(n) if db else []):
                        rows.append({**t, "actions": db.actions(t["id"]), "steps": db.steps(t["id"])})
                    conn.sendall(json.dumps(rows, default=str).encode())
                elif cmd == b"show":
                    if not hud.quitting:
                        now = time.monotonic()
                        if now - last_show[0] >= 0.8:
                            last_show[0] = now
                            hud.show_panel(focus=True)
                        conn.sendall(b"ok")
                elif cmd == b"setup":     # same as the tray menu's "Connect / change API keys"
                    hud.open_setup()
                elif cmd == b"hide":
                    hud.hide_panel()
                elif cmd == b"listen":
                    hud.start_listening()
                elif cmd in (b"dock_cycle", b"dock_pop", b"dock_close", b"dock_back") or cmd.startswith(b"dock_resize "):
                    if cmd == b"dock_cycle":
                        hud.cycle_dock_size()
                    elif cmd == b"dock_pop":
                        hud.undock("float")
                    elif cmd == b"dock_close":
                        hud.undock("close")
                    elif cmd == b"dock_back":
                        hud.redock()
                    else:
                        parts = cmd.split()[1:3]
                        if len(parts) == 2:
                            dw, dh = _finite(parts[0]), _finite(parts[1])
                            hud.resize_dock(dw, dh)
                    conn.sendall(json.dumps({"docked": hud.docked, "size": list(hud._panel_size())}).encode())
                elif cmd == b"quit":
                    hud.quit()
        except Exception:
            log.debug("control socket request failed", exc_info=True)

    pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="ctrl")
    while not hud.quitting:
        try:
            conn, _ = server.accept()
            pool.submit(handle, conn)
        except Exception:
            time.sleep(0.5)


def main():
    from ..config import SETTINGS, settings
    if not settings().get("done") and (SETTINGS.exists() or not (DATA / "memory.vault").exists()):       # a new owner: the setup comes first
        from ..wizard import main as first_setup
        first_setup()
        return
    setup_logging()
    server = claim_single_instance()
    if server is None:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    try:  # Angelic's own identity in the taskbar (its icon and name, not Python's)
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Angelic.CelestialPlanetaryAI")
    except Exception:
        pass
    import webview

    from . import winutil
    hud = Hud()
    threading.Thread(target=serve_instance_requests, args=(server, hud, new_token()), daemon=True).start()
    icon = winutil.ensure_icon(WEB / "angelic.ico")
    bridge = Bridge(hud)
    dot_bridge = DotBridge(hud)
    wl, wt, wr, wb = winutil.work_area()
    common = dict(frameless=True, on_top=True, transparent=True, hidden=False, resizable=False,
                  shadow=False, background_color="#000000", min_size=(40, 40))
    hud.dot = webview.create_window(DOT_TITLE, url=str(WEB / "dot.html"), width=DOT, height=DOT,
                                    x=wr - DOT - 10, y=wb - DOT - 10, easy_drag=True, focus=False, js_api=dot_bridge, **common)
    hud.panel = webview.create_window(PANEL_TITLE, url=str(WEB / "panel.html"), width=PANEL_W, height=PANEL_H,
                                      x=wr - PANEL_W - 10, y=wb - PANEL_H - DOT - 10, easy_drag=False, focus=True,
                                      js_api=bridge, **common)
    log.info("starting %s", hud.name)
    # the face and panel are local files: drop the web view's HTTP cache so an update always shows up
    # (only cached copies of Angelic's own page files; cookies, logins and settings are kept)
    import shutil
    shutil.rmtree(DATA / "webview" / "EBWebView" / "Default" / "Cache", ignore_errors=True)
    webview.start(hud.on_start, gui="edgechromium", private_mode=False, storage_path=str(DATA / "webview"),
                  icon=str(icon))
    os._exit(0)
