"""Angelic's eyes on the screen, all day: he reads what you are working on, so he can notice, wonder and lend a hand.

- Every few seconds a tiny grey thumbnail of the window in front says whether anything changed. Only when something new has settled does he
  read the words, with Windows' own offline text recognition, at most every `EVERY` seconds and never while the processor is busy.
- What he read stays in memory (the last half hour), never on the disk, without passwords, keys and card numbers. Private windows (sign-in
  pages, banks, private browsing, password managers, chats) are never looked at, and neither is anything while the laptop is locked.
- He does it only after the user has said so ("watch my screen"), a sign on the screen shows it, and "stop watching my screen" or the menu next to
  the clock ends it.
- Two things come of it: an error that stays on the screen, and now and then the question whether he could do part of this better or faster
  than you. For that question the words go to one online service only (`asks`): Groq when it is connected, otherwise the brain they chose.
"""
from __future__ import annotations

import collections
import ctypes
import difflib
import logging
import re
import threading
import time

import numpy as np

from .core.redact import redact

log = logging.getLogger("angelic.observer")
EVERY = 14.0


def asks() -> frozenset:
    """The one service that words from the screen may go to."""
    import os
    if os.getenv("GROQ_API_KEY"):
        return frozenset({"groq"})
    from . import config
    c = config.load_config()["brains"]
    return frozenset([next((b["provider"] for b in c if os.getenv(b.get("api_key_env", ""))), "none")])


def _asks_name() -> str:
    from .providers import BY_ID
    sid = next(iter(asks()))
    return BY_ID[sid]["name"] if sid in BY_ID else "the brain you chose"


CHATS = re.compile(r"whats ?app|telegram|messenger|signal\b|\bdiscord|instagram|\bmessages\b|gmail|outlook|\binbox\b|\bmail\b|snapchat|tinder|"
                   r"\bslack\b|\bmicrosoft teams\b|\bteams\b|proton\s?mail|twitter|\bx\.com\b|reddit|facebook|linkedin|element\b|1password|bitwarden|keepass|lastpass|dashlane|authenticator", re.I)
TROUBLE = re.compile(r"\b(traceback \(most|(?:syntax|type|value|name|key|index|attribute|import|modulenotfound|reference|runtime|permission|filenotfound)error\b|unhandled exception|fatal error|"
                     r"error:|failed to |cannot find|could not |couldn't |is not recognized as|access is denied|not responding|no such file|connection refused|"
                     r"something went wrong|this site can.t be reached|exit code [1-9]|build failed|compilation error)", re.I)


def same(a: str, b: str) -> bool:
    return difflib.SequenceMatcher(None, a[:120].lower(), b[:120].lower()).ratio() > 0.8


class Observer:
    def __init__(self, hud, clock=time.time):
        self.hud, self.clock = hud, clock
        self.cfg = getattr(hud, "hcfg", None) or {}
        self.agreed = getattr(hud, "_state_get", lambda k, d: d)("reads_along_agreed", None)      # None: never asked, True / False: what the user said
        self.on = bool(self.cfg.get("watch_screen", True)) and self.agreed is True
        never = [str(x) for x in self.cfg.get("never_read") or [] if str(x).strip()]
        self.never = re.compile("|".join(map(re.escape, never)), re.I) if never else None
        self.seen: collections.deque = collections.deque(maxlen=60)       # {"at", "app", "title", "text"}
        self.lock = threading.Lock()
        self.thumb = self.read_thumb = None
        self.read_at, self.reads, self.cost = 0.0, 0, 0.0
        self.trouble: dict = {}                                            # an error that is on the screen: {"line", "since", "last", "app"}
        self.offered_at, self.working = clock(), {"on": "", "since": clock(), "reads": 0}

    def switch(self, on: bool) -> str:
        if on and getattr(self.hud, "from_afar", False):
            return "Only you can switch that on: say it, type it in my panel, or use my menu next to the clock."
        if on and not self.cfg.get("watch_screen", True):
            return "Reading along is switched off in config.yaml (hud: watch_screen). Set it to ask first."
        self.on = on
        self.hud._state_set("reads_along_agreed", on)
        self.sign()
        with self.lock:
            self.seen.clear()
        self.trouble, self.thumb = {}, None
        return ("I'm reading along on your screen now; the sign at the top shows it. The words stay on this laptop, in memory, for half an hour. To see whether I can help, "
                f"some of them go to one online service, {_asks_name()}. I never read private windows, banks, chats or mail. Say \"stop watching my screen\" to end it." if on else
                "I've stopped reading your screen and forgot what I had read. Say \"watch my screen\" when you want me to look along again.")

    def sign(self):
        from .env import computer as pc
        pc.live_sign("\u25cf Angelic reads this screen \u00b7 say \u201cstop watching my screen\u201d" if self.on else "", "screen")
        tray = getattr(self.hud, "tray", None)
        if tray is not None:
            try:
                tray.update_menu()                             # (its tick mark)
            except Exception:
                log.debug("the menu next to the clock", exc_info=True)

    # ── may he look? ──
    def unwanted(self, app: str, title: str) -> bool:
        """Private, or on the user's own list (config.yaml > hud > never_read)."""
        return self.private(app, title) or self.never is not None and bool(self.never.search(f"{app} {title}"))

    @staticmethod
    def private(app: str, title: str) -> bool:
        from .character import MONEY
        from .initiative import PRIVATE
        return bool(PRIVATE.search(title) or MONEY.search(title) or CHATS.search(f"{app} {title}"))

    def _window(self) -> dict | None:
        screen = self.hud.ctx.extra.get("screen")
        w = screen.current if screen else None
        if not self.on or not w or self.hud.locked or self.hud.busy or self.unwanted(w["app"], w["title"]):
            return None
        return w

    # ── looking ──
    @staticmethod
    def _live_fg() -> tuple | None:
        """Read live foreground (hwnd, app, title, rect) directly so TOCTOU window switches can never capture a private window."""
        import os
        import psutil
        from ctypes import wintypes as wt
        u, rc, pid = ctypes.windll.user32, wt.RECT(), wt.DWORD()
        hwnd = u.GetForegroundWindow()
        if not hwnd:
            return None
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == os.getpid() or not u.GetWindowRect(hwnd, ctypes.byref(rc)) or rc.right - rc.left < 200 or rc.bottom - rc.top < 120:
            return None
        n = u.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, buf, n + 1)
        try:
            app = psutil.Process(pid.value).name().removesuffix(".exe")
        except Exception:
            app = ""
        return hwnd, app, buf.value, (rc.left, rc.top, rc.right, rc.bottom)

    def look(self) -> bool:
        """One glance. True if he read something new."""
        import psutil

        from .env import ocr
        from .hud import winutil
        w, now = self._window(), self.clock()
        if w is None or winutil.idle_seconds() > 150:
            self.thumb = None
            return False
        fg = self._live_fg()
        if fg is None:
            return False
        hwnd, app, title, rect = fg
        if self.unwanted(app, title):
            self.thumb = None
            return False
        img, _, _ = ocr.grab(rect)
        # Verify the EXACT same non-private window stayed in front during grab
        fg2 = self._live_fg()
        if fg2 is None or fg2[0] != hwnd or not self.on or self.unwanted(fg2[1], fg2[2]):
            return False
        thumb = np.asarray(img.resize((64, 36)).convert("L"), np.int16)
        was, self.thumb = self.thumb, thumb
        settled = was is not None and np.abs(thumb - was).mean() < 2.5
        new = self.read_thumb is None or np.abs(thumb - self.read_thumb).mean() > 1.2
        if not settled or now - self.read_at < EVERY or not new and now - self.read_at < 90 or psutil.cpu_percent(None) > 70:
            return False
        t0 = time.perf_counter()
        lines = [x.text for x in ocr.read_image(img, scale=1.4 if img.width * img.height < 1_100_000 else 1.0)]
        self.cost += time.perf_counter() - t0
        self.read_thumb, self.read_at, self.reads = thumb, now, self.reads + 1
        fg3 = self._live_fg()
        if fg3 is None or fg3[0] != hwnd or not self.on or self.unwanted(fg3[1], fg3[2]):
            return False
        self.take(app or w["app"], title or w["title"], lines)
        return True

    def take(self, app: str, title: str, lines: list[str]):
        """What was read, kept for a while."""
        from .initiative import clean
        text = redact("\n".join(x for x in lines if len(x) > 1))[:5000]
        now, what = self.clock(), clean(title)
        with self.lock:
            self.seen.append({"at": now, "app": app, "title": what, "text": text})
            while self.seen and now - self.seen[0]["at"] > 1800:
                self.seen.popleft()
        if self.working["on"] != f"{app}|{what}":
            self.working = {"on": f"{app}|{what}", "since": now, "reads": 0}
        self.working["reads"] += 1
        self._trouble(app, [x for x in text.split("\n") if TROUBLE.search(x)])

    def _trouble(self, app: str, bad: list[str]):
        now, t = self.clock(), self.trouble
        if t and not any(same(t["line"], x) for x in bad):
            if now - t["last"] > 40:
                self.trouble = {}
        elif t:
            t["last"] = now
            if now - t["since"] > 75 and not t.get("told"):
                t["told"] = True
                mind = self.hud.ctx.extra.get("initiative")
                if mind:
                    around = self.context(1200)
                    mind.notice("stuck: " + re.sub(r"\d+", "#", t["line"])[:80], f"This error has been on their screen in {app} for over a minute, so they may be stuck: \"{t['line'][:300]}\". "
                                f"What is around it:\n{around}\nSay what it means and the exact fix if you know it.", 2, 5400, still=lambda: bool(self.trouble) and self.trouble is t)
        if not self.trouble and bad:
            self.trouble = {"line": bad[-1], "since": now, "last": now, "app": app}

    # ── what comes of it ──
    def context(self, room: int = 2600) -> str:
        """The words on the screen now."""
        with self.lock:
            return self.seen[-1]["text"][:room] if self.seen else ""

    def maybe_offer(self):
        """Now and then, well into something: could I do part of this better or faster?"""
        now, w = self.clock(), self.working
        if now - self.offered_at < float(self.cfg.get("help_every_minutes", 12)) * 60 or now - w["since"] < 200 or w["reads"] < 3 or not self.seen or now - self.seen[-1]["at"] > 120:
            return
        mind = self.hud.ctx.extra.get("initiative")
        if mind is None:
            return
        self.offered_at = now
        with self.lock:
            last, before = self.seen[-1], [x for x in self.seen if f"{x['app']}|{x['title']}" == w["on"]][:-1]
        old = before[0]["text"].split("\n") if before else []
        fresh = [x for x in last["text"].split("\n") if x not in old][:25]
        on = w["on"]
        mind.notice("contribute", f"They have been working on \"{last['title']}\" in {last['app']} for {int((now - w['since']) / 60)} minutes. On their screen now:\n{last['text'][:2400]}\n"
                    + (f"New since they began: {' / '.join(fresh)[:600]}\n" if old else "")
                    + "Is there one concrete thing here you could do for them better or faster than they can by hand (fix, finish, compute, look up, sort, write, check), or a mistake they haven't seen? "
                    "Then say exactly what, naming it, and that a yes is enough. If nothing really stands out: null.", 1, 300, still=lambda: self.working["on"] == on)

    def story(self, minutes: float = 30) -> str:
        with self.lock:
            rows = [x for x in self.seen if self.clock() - x["at"] < minutes * 60]
        if not self.on:
            return "I'm not reading the screen. I only do that when you say \"watch my screen\"."
        if not rows:
            return "I haven't read anything on the screen lately (private windows, chats and mail I never read)."
        out, last = [], ""
        for x in rows:
            if x["title"] != last:
                out.append(f"--- {time.strftime('%H:%M', time.localtime(x['at']))} {x['app']}: {x['title']}\n{x['text'][:900]}")
                last = x["title"]
        return "\n".join(out[-8:])

    def summary(self) -> str:
        """For the user: which windows he read, and a line of each."""
        if not self.on or not self.seen:
            return self.story()
        with self.lock:
            rows = list(self.seen)
        by: dict = {}
        for x in rows:
            by.setdefault((x["app"], x["title"]), []).append(x)
        ago = max(1, round((self.clock() - rows[0]["at"]) / 60))
        out = [f"In the last {'minute' if ago == 1 else f'{ago} minutes'} I read along in {'one window' if len(by) == 1 else f'{len(by)} windows'}:"]
        for (app, title), xs in list(by.items())[-6:]:
            words = [w for w in xs[-1]["text"].split("\n") if len(w.split()) >= 5]
            out.append(f"- {app}: {title}" + (f" (for example: \"{words[len(words) // 2][:110]}\")" if words else ""))
        if self.trouble:
            out.append(f"There's an error on the screen: \"{self.trouble['line'][:160]}\".")
        return "\n".join(out)

    def start(self):
        threading.Thread(target=self._run, name="observer", daemon=True).start()

    def _run(self):
        broken = ""
        if self.on:
            self.sign()
        elif self.agreed is None and self.cfg.get("watch_screen", True) and not self.hud._state_get("reads_along_told", False):
            time.sleep(45)
            if self.on or getattr(self.hud, "quitting", False):
                pass
            else:                                                   # once: he used to do this by himself
                self.hud.emit(type="reply", text="By the way: I no longer read along on your screen by myself. If you want me to notice errors and offer help while you work, say \"watch my screen\"; "
                                                 "a sign at the top then shows it, and \"stop watching my screen\" ends it.")
                self.hud._state_set("reads_along_told", True)
        while not getattr(self.hud, "quitting", False):
            time.sleep(4)
            try:
                self.look()
                self.maybe_offer()
                broken = ""
            except Exception as e:
                if broken != type(e).__name__:
                    broken = type(e).__name__
                    log.exception("watching the screen")
