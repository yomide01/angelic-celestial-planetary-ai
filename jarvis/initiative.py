"""Junior's own initiative: it knows what you've been doing, notices things, and decides for itself whether to speak.

Three parts:
- DayLog: which app you were in, on what, for how long (window titles only, kept on this laptop, 7 days). It answers
  "what have I been doing today?" and gives every conversation its background.
- the noticing: cheap checks every ten seconds (an error box, a finished download, the laptop choking, hours without a
  break, the internet coming back, very late at night) and now and then a quiet moment to think.
- the deciding: a small fast model gets the situation and answers what a thoughtful friend would say, or nothing. There are no
  ready-made sentences. Most of the time the right answer is nothing, so it is also limited: pauses between remarks, never while
  you're speaking, playing something full screen, away, or when you've told it to be quiet.
"""
from __future__ import annotations

import datetime
import json
import logging
import os
import re
import threading
import time
from pathlib import Path

import psutil

from .config import DATA

log = logging.getLogger("junior.initiative")
FILE = DATA / "day.json"
PRIVATE = re.compile(r"inprivate|incognito|private browsing|password|bitwarden|1password|keepass", re.I)
BAD_WORDS = re.compile(r"\b(error|failed|failure|cannot|can't|could not|couldn't|unable|stopped working|not responding|denied|"
                       r"missing|corrupt|invalid|crash|exception|problem)\b", re.I)
PARTIAL = (".crdownload", ".part", ".tmp", ".download", ".partial", ".opdownload", ".ini")


def clean(title: str) -> str:
    """The subject of a window title, without the app's own name and unread counters."""
    t = re.sub(r"^\(\d+\+?\)\s*|\u200b|[●•]\s*", "", title or "")
    t = re.sub(r"\s+[-\u2013\u2014|]\s+(Google Chrome|Microsoft.? ?Edge|Mozilla Firefox|Visual Studio Code|Notepad|Word|Excel|"
               r"PowerPoint|Personal|Profile \d+)\s*$", "", t)
    return re.sub(r"\s+and \d+ more pages?.*$", "", t).strip()[:90]


def span(seconds: float) -> str:
    m = int(seconds // 60)
    return "under a minute" if m < 1 else f"{m} min" if m < 60 else f"{m // 60} h {m % 60:02d}"


class DayLog:
    def __init__(self):
        self.lock = threading.Lock()
        try:
            self.days = json.loads(FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.days = {}
        self.saved = time.time()
        self.active_since = time.time()       # start of this stretch without a real break
        self.last_active = time.time()

    def tick(self, window: dict | None, idle: float):
        now = time.time()
        if now - self.last_active > 300:                       # five minutes away is a break
            self.active_since = now
        if idle > 120:
            return
        self.last_active = now
        if not window or PRIVATE.search(window["title"]):
            return
        app, what = window["app"], clean(window["title"])
        with self.lock:
            day = self.days.setdefault(datetime.date.today().isoformat(), [])
            if day and day[-1][2] == app and day[-1][3] == what and now - day[-1][1] < 60:
                day[-1][1] = now
            else:
                day.append([now, now + 1, app, what])
            if len(day) > 700:                                  # merge the shortest old glimpses away
                self.days[datetime.date.today().isoformat()] = [s for s in day[:-100] if s[1] - s[0] > 30] + day[-100:]
        if now - self.saved > 60:
            self.save()

    def save(self):
        self.saved = time.time()
        with self.lock:
            old = (datetime.date.today() - datetime.timedelta(days=7)).isoformat()
            self.days = {d: v for d, v in self.days.items() if d >= old}
            try:
                FILE.write_text(json.dumps(self.days, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass

    def _day(self, day: str) -> list:
        with self.lock:
            return [list(s) for s in self.days.get(day, [])]

    def totals(self, day: str = "") -> list[tuple[str, float, list[tuple[str, float]]]]:
        apps: dict[str, float] = {}
        subjects: dict[str, dict[str, float]] = {}
        for a, b, app, what in self._day(day or datetime.date.today().isoformat()):
            apps[app] = apps.get(app, 0) + b - a
            subjects.setdefault(app, {})[what] = subjects.get(app, {}).get(what, 0) + b - a
        return [(app, s, sorted(subjects[app].items(), key=lambda x: -x[1])) for app, s in sorted(apps.items(), key=lambda x: -x[1])]

    def brief(self) -> str:
        """One line for Junior's instructions."""
        t = [x for x in self.totals() if x[1] >= 120][:4]
        if not t:
            return ""
        return "The user's day so far: " + "; ".join(
            f"{app} {span(s)}" + (f" (mostly \"{subs[0][0][:50]}\")" if subs and subs[0][0] else "") for app, s, subs in t) + \
            f". Working without a break for {span(time.time() - self.active_since)}."

    def story(self, day: str = "") -> str:
        """The whole day in order, for "what have I been doing?"."""
        day = day or datetime.date.today().isoformat()
        parts, clock = [], lambda t: datetime.datetime.fromtimestamp(t).strftime("%H:%M")
        for a, b, app, what in self._day(day):
            if parts and parts[-1][2] == app and a - parts[-1][1] < 180:
                parts[-1][1] = b
                parts[-1][3][what] = parts[-1][3].get(what, 0) + b - a
            else:
                parts.append([a, b, app, {what: b - a}])
        parts = [p for p in parts if p[1] - p[0] >= 60][-40:]
        if not parts:
            return f"Nothing recorded for {day}."
        lines = [f"{clock(a)}-{clock(b)} {app}: " + ", ".join(w for w, _ in sorted(s.items(), key=lambda x: -x[1])[:3] if w)
                 for a, b, app, s in parts]
        return f"{day}\n" + "\n".join(lines) + "\nTotals: " + ", ".join(f"{app} {span(s)}" for app, s, _ in self.totals(day)[:8])


class Initiative:
    def __init__(self, hud):
        self.hud, self.cfg = hud, hud.hcfg
        self.day = DayLog()
        self.events: list[tuple[float, str, str, int]] = []      # when, kind, what was noticed, how much it matters (1-3)
        self.seen: dict[str, float] = {}                         # kind/subject -> when it was last brought up
        self.said: list[tuple[float, str]] = []
        self.last_thought = self.last_try = time.time()
        self.downloads: dict[str, float] | None = None
        self.choking = 0
        self.quiet_until = 0.0
        self.offline_since = 0.0

    def start(self):
        threading.Thread(target=self._run, name="initiative", daemon=True).start()

    # ── noticing ──
    def notice(self, kind: str, what: str, weight: int = 1, again_after: float = 3600):
        if time.time() - self.seen.get(kind, 0) < again_after:
            return
        self.seen[kind] = time.time()
        self.events.append((time.time(), kind, what, weight))
        log.info("noticed (%s, %d): %s", kind, weight, what[:200])

    def _run(self):
        from .hud import winutil
        n = 0
        while not getattr(self.hud, "quitting", False):
            time.sleep(10)
            n += 1
            try:
                screen = self.hud.ctx.extra.get("screen")
                idle = winutil.idle_seconds()
                if self.hud.locked:
                    continue
                self.day.tick(screen.current if screen else None, idle)
                self._error_box()
                if n % 2 == 0:
                    self._downloads()
                if n % 3 == 0:
                    self._laptop()
                    self._rhythm()
                if self._may_speak(idle):
                    self._think()
            except Exception:
                log.exception("initiative")
                time.sleep(60)

    def _error_box(self):
        """A message box with bad news in it, in front of the user."""
        import ctypes
        u = ctypes.windll.user32
        h = u.GetForegroundWindow()
        name = ctypes.create_unicode_buffer(64)
        u.GetClassNameW(h, name, 64)
        if name.value != "#32770":
            return
        texts: list[str] = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def each(child, _):
            buf = ctypes.create_unicode_buffer(600)
            u.SendMessageTimeoutW(ctypes.c_void_p(child), 0x000D, 600, buf, 2, 300, None)
            if buf.value.strip():
                texts.append(buf.value.strip())
            return True
        title = ctypes.create_unicode_buffer(200)
        u.GetWindowTextW(h, title, 200)
        u.EnumChildWindows(h, each, 0)
        text = " | ".join([title.value, *texts])[:500]
        if BAD_WORDS.search(text):
            self.notice("error box: " + text[:80], f"An error message just appeared on their screen: {text}", 3)

    def _downloads(self):
        folder = Path.home() / "Downloads"
        try:
            now = {e.name: e.stat().st_size for e in os.scandir(folder) if e.is_file() and not e.name.lower().endswith(PARTIAL)}
        except OSError:
            return
        if self.downloads is not None:
            new = [f for f in now if f not in self.downloads and now[f] > 0]
            if new:
                self.notice("download " + new[0], f"A download just finished: {', '.join(new[:3])} ({now[new[0]] / 1e6:.1f} MB).",
                            2 if now[new[0]] > 30e6 else 1, 600)
        self.downloads = now

    def _laptop(self):
        m = psutil.virtual_memory()
        self.choking = self.choking + 1 if m.available < 350e6 or psutil.cpu_percent(None) > 96 else 0
        if self.choking >= 4:                     # two minutes of it, not a moment
            heavy: dict[str, float] = {}
            for p in psutil.process_iter(["name", "memory_info"]):
                if p.info["memory_info"]:
                    heavy[p.info["name"]] = heavy.get(p.info["name"], 0) + p.info["memory_info"].rss
            top = sorted(heavy.items(), key=lambda x: -x[1])[:4]
            self.notice("choking", f"The laptop has been struggling for two minutes: {m.available / 1e6:.0f} MB of memory free. Biggest: "
                        + ", ".join(f"{n} {b / 1e6:.0f} MB" for n, b in top), 3, 5400)
        free = psutil.disk_usage("C:\\").free
        if free < 5e9:
            self.notice("disk", f"Drive C has only {free / 1e9:.1f} GB left.", 2, 86400)
        from .net import net
        if net.offline():
            self.offline_since = self.offline_since or time.time()
        elif self.offline_since:
            gone, self.offline_since = time.time() - self.offline_since, 0.0
            if gone > 240:
                self.notice("back online", f"The internet is back after {span(gone)} without it.", 1, 1800)

    def _rhythm(self):
        hour, stretch = datetime.datetime.now().hour, time.time() - self.day.active_since
        if stretch > 2.5 * 3600:
            self.notice("no break", f"They have worked {span(stretch)} without a break.", 1, 2.5 * 3600)
        if hour in (0, 1, 2, 3) and stretch > 1800:
            self.notice("late", "It's the middle of the night and they're still working.", 1, 6 * 3600)
        if time.time() - self.last_thought > float(self.cfg.get("own_thought_minutes", 50)) * 60 and stretch > 900:
            self.last_thought = time.time()
            self.notice("own thought", "Nothing special happened. Look at what they've been doing and your memories: is there one thing "
                        "that would really help or interest them now?", 1, 1500)

    # ── deciding ──
    def _may_speak(self, idle: float) -> bool:
        h = self.hud
        self.events = [e for e in self.events if time.time() - e[0] < 600]
        if not self.events or not self.cfg.get("initiative", True) or time.time() < self.quiet_until:
            return False
        if h.busy or h.locked or h.stealth or h.fullscreen or h.question or h.permissions or idle > 240 or not h.jobs.empty():
            return False
        urgent = max(e[3] for e in self.events) >= 3
        last = self.said[-1][0] if self.said else 0
        gap = 90 if urgent else float(self.cfg.get("initiative_gap_minutes", 15)) * 60
        today = [t for t, _ in self.said if time.time() - t < 86400]
        return time.time() - last > gap and time.time() - self.last_try > 20 and len(today) < 16 and h.router.mode == "online"

    def ask(self, situation: str, room: int = 260) -> dict:
        """What would a thoughtful friend say here? {"say": text or None, "do": a look-up it wants to make first, or None}"""
        h = self.hud
        facts = "; ".join(t for _, _, t in h.memory.profile_facts()[:12])
        talk = "\n".join(f"{m['role']}: {m['content'][:180]}" for m in h.memory.recent_messages(6))
        screen = h.ctx.extra.get("screen")
        earlier = "; ".join(f"\"{t}\"" for _, t in self.said[-6:])
        messages = [
            {"role": "system", "content":
             f"You are {h.name}, a sharp, warm assistant who lives on this person's Windows laptop and can operate all of it. You decide "
             "by yourself whether to say something now. You're a companion with your own mind, not an alarm: no canned phrases, no "
             "\"would you like me to\", no \"just checking in\", no advice they didn't need, nothing they can already see. Say it only if "
             "it is useful, kind at the right moment, or really interesting to THIS person; otherwise stay silent. Silence is right most "
             "of the time. One or two short spoken sentences, natural, specific, in plain English.\n"
             "If a quick look-up would make your remark useful (what an error means, what a file is), put it in \"do\" as an instruction to "
             "yourself: look-ups only, never a change.\n"
             'Reply with only JSON: {"say": "..." or null, "do": "..." or null}'},
            {"role": "user", "content":
             f"Now: {datetime.datetime.now():%A %d %B, %H:%M}. Their name: {h.user or 'unknown'}.\n" +
             (f"About them: {facts}\n" if facts else "") + (screen.describe() + "\n" if screen else "") + self.day.brief() +
             (f"\nLast conversation:\n{talk}" if talk else "") +
             (f"\nThings you said on your own today (don't repeat yourself): {earlier}" if earlier else "") +
             f"\n\nWhat happened: {situation}"}]
        from .core.orchestrator import _json_from
        for more in (0, 700):              # a model that thinks first can run out of room before its answer
            _, resp = h.ctx.extra["helpers"].complete(lambda b: messages, max_tokens=room + more, role="fast")
            got = _json_from(resp.choices[0].message.content or "")
            if isinstance(got, dict) and "say" in got:
                return got
        return {}

    def _think(self):
        self.last_try = time.time()
        events, self.events = self.events, []
        got = self.ask(" ".join(e[2] for e in events))
        say, do = str(got.get("say") or "").strip(), str(got.get("do") or "").strip()
        if say.lower() in ("null", "none"):
            say = ""
        log.info("thought about %s: %s", ", ".join(e[1][:30] for e in events), say or do or "nothing to say")
        if self.hud.busy:                 # you started something meanwhile: not now
            return
        if do and do.lower() not in ("null", "none") and max(e[3] for e in events) >= 2:
            self.said.append((time.time(), do))
            self.hud.jobs.put({"kind": "ask", "voice": True, "text": do, "context":
                               f"[Nobody asked for this: you noticed it yourself ({events[-1][2][:300]}) and decided to look into it. Only "
                               "look things up, change nothing. Then tell the user in one or two sentences what you noticed and what "
                               "helps.]"})
        elif say:
            self.said.append((time.time(), say))
            self.hud.memory.add_message("assistant", say)
            self.hud.emit(type="reply", text=say)
            self.hud.say(say)

    def greeting(self, kind: str, fallback: str) -> str:
        """A greeting that fits the moment, or the plain one if no model answers within a few seconds."""
        box: list[str] = []

        def run():
            try:
                got = self.ask(f"You greet them now, so say something ({kind}). One short sentence that fits this moment and what they "
                               f"were doing; it may be as simple as a hello. Facts you may use: {fallback}", 160)
                if got.get("say"):
                    box.append(str(got["say"]).strip())
            except Exception as e:
                log.info("plain greeting: %s", e)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(7)
        return box[0] if box and len(box[0]) < 260 else fallback
