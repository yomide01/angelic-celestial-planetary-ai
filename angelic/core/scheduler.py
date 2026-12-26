"""Reminders, alarms and timers that survive restarts, plus the battery watch.

Everything is stored in data/schedule.db. One background thread checks every second what's due and calls
`on_fire(item, missed)`; the HUD turns that into a Windows notification, a message in the panel and speech (an
alarm keeps ringing until you say stop). What came due while Angelic was off or the laptop slept is told once, however
late it is, as "missed"; an alarm or timer that is less than two hours late still rings. For the next alarm a Windows
wake timer is set, so a sleeping laptop wakes up for it (no administrator rights, nothing in the Task Scheduler).
"""
from __future__ import annotations

import ctypes
import logging
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from . import when as when_

log = logging.getLogger("angelic.scheduler")
KINDS = ("reminder", "alarm", "timer", "task")   # task = a scheduled job (cron): Angelic DOES the text when due


_NEVER = re.compile(r"\s*every\s+0+\s*[mh]", re.I)      # "every 0 minutes" would never get past now
LATE = 90                                               # seconds: from here on it is told as late
RING_LATE = 2 * 3600                                    # an alarm later than this is told, not rung
JOB_LATE = 86400                                        # a job later than this isn't done by itself any more, only told
WAKE_EARLY = 25                                         # seconds the laptop gets to come out of its sleep
RINGS = ("alarm", "timer")


class WakeTimer:
    """One Windows waitable timer that brings the laptop out of sleep. It belongs to this process: Angelic closed, it is gone.
    (Windows must allow wake timers in the power plan; on battery many laptops don't.)"""
    def __init__(self):
        self.at: float | None = None
        self._awake = False
        self._k = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k.CreateWaitableTimerW.restype = ctypes.c_void_p
        self._k.CreateWaitableTimerW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        self._k.SetWaitableTimer.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_longlong), ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
        self._k.CancelWaitableTimer.argtypes = self._k.CloseHandle.argtypes = [ctypes.c_void_p]
        self._k.SetThreadExecutionState.argtypes = [ctypes.c_uint]
        self._h = self._k.CreateWaitableTimerW(None, 1, None)
        if not self._h:
            raise ctypes.WinError(ctypes.get_last_error())

    def set(self, at: float | None) -> bool:
        """Wake the laptop at this moment (None = no more). True when Windows took it."""
        if at == self.at:
            return True
        self.at = at
        if at is None:
            return bool(self._k.CancelWaitableTimer(self._h))
        moment = ctypes.c_longlong(int((at + 11644473600) * 10_000_000))      # a clock time (UTC, since 1601), so that it holds through sleep
        ctypes.set_last_error(0)
        ok = bool(self._k.SetWaitableTimer(self._h, ctypes.byref(moment), 0, None, None, 1))
        err = ctypes.get_last_error()
        if not ok or err == 50:                                               # 50: set, but this laptop can't be woken by it
            log.warning("wake timer: %s", ctypes.FormatError(err))
            return False
        log.info("wake timer set for %s",datetime.fromtimestamp(at).strftime("%Y-%m-%d %H:%M:%S"))
        return True

    def stay_awake(self, on: bool) -> None:
        """Woken by a timer, Windows goes back to sleep within minutes: not while the alarm rings. (Counts for the calling thread.)"""
        if on != self._awake:
            self._awake = on
            self._k.SetThreadExecutionState(0x80000000 | (0x1 | 0x2 if on else 0))

    def close(self):
        if self._h:
            self.stay_awake(False)
            self._k.CloseHandle(self._h)
            self._h = None


_SMALL = frozenset("a an the to my me i of for and on in at by is it its that this about please remind reminder reminders alarm timer task user you your set up some with".split())


def _stem(w: str) -> str:
    w = re.sub(r"(?<=\w{3})(?:ing|ed|es|s)$", "", w)
    return w[:-1] if len(w) > 3 and w.endswith("e") else w


def alike(a: str, b: str, part: bool = False) -> bool:
    """Do two reminders say the same ("water the plant", "Remind me to water my plants")? `part`: all words of `a` in `b` are enough."""
    x, y = ({_stem(w) for w in re.findall(r"[^\W_]+", t.lower()) if w not in _SMALL} for t in (a, b))
    if not x or not y:
        return False
    return x <= y if part else len(x & y) >= 0.75 * len(x | y)


class Scheduler:
    def __init__(self, path: Path, on_fire: Callable[[dict, bool], None] | None = None,
                 on_battery: Callable[[str, int, bool], None] | None = None):
        self.path = Path(path)
        self.on_fire = on_fire
        self.on_battery = on_battery
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False, timeout=5.0)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA busy_timeout=5000")
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA journal_size_limit=1048576")
        with self._db:
            self._db.execute("""create table if not exists items (
                id integer primary key autoincrement, kind text, text text, due real, repeat text default 'none',
                status text default 'pending', created real, fired real, snoozed integer default 0)""")
            self._db.execute("create table if not exists settings (key text primary key, value text)")
        self._battery_state: dict[str, bool] = {}
        self.last_fired: int | None = None
        self._wake: WakeTimer | None = None
        self._rang = 0.0

    # ── storage ──
    def add(self, kind: str, text: str, due: datetime, repeat: str = "none") -> dict:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        if not when_.valid_repeat(repeat) or _NEVER.match(repeat or ""):
            raise ValueError("repeat must be none, hourly, daily, weekdays, weekly or 'every N minutes/hours'")
        while (repeat or "").lower().strip() == "weekdays" and due.weekday() >= 5:     # "weekdays at 8" said on a Friday starts on Monday
            due += timedelta(days=1)
        with self._lock, self._db:
            cur = self._db.execute("insert into items (kind, text, due, repeat, created) values (?,?,?,?,?)",
                                   (kind, text.strip(), due.timestamp(), (repeat or "none").lower(), time.time()))
        return self.get(cur.lastrowid)

    def get(self, item_id: int) -> dict | None:
        with self._lock:
            row = self._db.execute("select * from items where id=?", (item_id,)).fetchone()
        return dict(row) if row else None

    def pending(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute("select * from items where status='pending' order by due").fetchall()
        return [dict(r) for r in rows]

    def cancel(self, item_id: int) -> dict | None:
        item = self.get(item_id)
        if not item or item["status"] != "pending":
            return None
        with self._lock, self._db:
            self._db.execute("update items set status='cancelled' where id=?", (item_id,))
        return item

    def change(self, item_id: int, due: datetime | None = None, repeat: str | None = None, text: str | None = None, kind: str | None = None) -> dict | None:
        """Another time, wording, kind or repeat for something still to come; it keeps its number. None = there is no such item."""
        item = self.get(item_id)
        if not item or item["status"] != "pending":
            return None
        repeat = (repeat or item["repeat"] or "none").lower().strip()
        if kind and kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        if not when_.valid_repeat(repeat) or _NEVER.match(repeat):
            raise ValueError("repeat must be none, hourly, daily, weekdays, weekly or 'every N minutes/hours'")
        due = due or datetime.fromtimestamp(item["due"])
        while repeat == "weekdays" and due.weekday() >= 5:
            due += timedelta(days=1)
        with self._lock, self._db:
            self._db.execute("update items set due=?, repeat=?, text=?, kind=? where id=? and status='pending'",
                             (due.timestamp(), repeat, (text or item["text"]).strip(), kind or item["kind"], item_id))
        return self.get(item_id)

    def find(self, words: str) -> list[dict]:
        """What is still to come with these words in it; when nothing has them literally, what means the same ("watering plants")."""
        w = words.lower().strip()
        there = self.pending()
        return [i for i in there if w and w in i["text"].lower()] or [i for i in there if w and alike(w, i["text"], part=True)]

    def snooze(self, item_id: int | None = None, minutes: float = 10) -> dict | None:
        """Push a reminder back (the one that just went off when no id is given)."""
        item_id = item_id or self.last_fired
        item = self.get(item_id) if item_id else None
        if not item:
            return None
        due = datetime.now() + timedelta(minutes=float(minutes))
        with self._lock, self._db:
            # still to come: move it. A repeating one that just went off gets a copy, so 7:00 every day doesn't become 7:10
            if item["status"] == "pending" and not (item["repeat"] != "none" and item["fired"]):
                self._db.execute("update items set due=?, snoozed=snoozed+1 where id=?", (due.timestamp(), item_id))
                return self.get(item_id)
            cur = self._db.execute("insert into items (kind, text, due, repeat, created, snoozed) values "
                                   "(?,?,?,'none',?,1)", (item["kind"], item["text"], due.timestamp(), time.time()))
        return self.get(cur.lastrowid)

    def wipe(self) -> int:
        """Every reminder, alarm and job goes, those that are over too; how many were still to come. (The battery levels stay.)"""
        with self._lock:
            n = len(self.pending())
            self._db.execute("pragma secure_delete=on")             # overwritten, not only marked as free
            with self._db:
                self._db.execute("delete from items")
            self._db.execute("vacuum")
            self._db.execute("pragma wal_checkpoint(truncate)").fetchall()
        return n

    def setting(self, key: str, default=None):
        with self._lock:
            row = self._db.execute("select value from settings where key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value) -> None:
        with self._lock, self._db:
            self._db.execute("insert or replace into settings (key, value) values (?,?)", (key, str(value)))

    # ── firing ──
    def _deliver_all(self, items: list[dict], now: float):
        """Of several alarms that were slept through (6:00, 6:10, 6:20) only the last one rings; the others are told."""
        rings = [i["id"] for i in items if i["kind"] in RINGS and now - i["due"] > LATE]
        for i in items:
            self._deliver(i, now, i["id"] not in rings[:-1])

    def _deliver(self, item: dict, now: float, ring: bool = True):
        """It is due: on time, or late because Angelic was off or the laptop slept. Whatever it is, it is told, and only once."""
        due = datetime.fromtimestamp(item["due"])
        if now - item["due"] > LATE and not _NEVER.match(item["repeat"] or ""):      # of a repeating one, the last time it was missed counts
            while (nxt := when_.next_repeat(due, item["repeat"], due)) and nxt.timestamp() <= now:
                due = nxt
        late, shown = now - due.timestamp(), dict(item, due=due.timestamp())
        if late <= LATE:
            return self._fire(item, False, shown, now)
        if item["kind"] in RINGS and late <= RING_LATE and ring:
            shown["text"] = f"{item['text']} (it was due at {due:%H:%M})"
            return self._fire(item, False, shown, now)                                # not `missed`: it rings
        if item["kind"] == "task" and late > JOB_LATE:
            shown["kind"] = "reminder"                                                # days later a job may do harm: told, not done
            shown["text"] = f"I couldn't do this job in time, so I left it: {item['text']}. Tell me if you still want it"
        if shown["kind"] != "task" and due.date() != datetime.fromtimestamp(now).date():
            shown["text"] += f" (it was for {due:%A} {due.day} {due:%B})"
        self._fire(item, True, shown, now)

    def _fire(self, item: dict, missed: bool, shown: dict | None = None, now: float | None = None):
        nxt = None if _NEVER.match(item["repeat"] or "") else when_.next_repeat(datetime.fromtimestamp(item["due"]), item["repeat"], datetime.fromtimestamp(now or time.time()))
        with self._lock, self._db:
            if nxt:
                self._db.execute("update items set due=?, fired=? where id=?", (nxt.timestamp(), time.time(),
                                                                                 item["id"]))
            else:
                self._db.execute("update items set status='fired', fired=? where id=?", (time.time(), item["id"]))
        self.last_fired = item["id"]
        log.info("%s %s: %s%s", item["kind"], item["id"], item["text"], " (missed)" if missed else "")
        if self.on_fire:
            try:
                self.on_fire(shown or item, missed)
            except Exception:
                log.exception("showing the reminder failed")

    def catch_up(self, now: float | None = None) -> list[dict]:
        """Tell what came due while Angelic was off, the oldest first."""
        now = now or time.time()
        late = [i for i in self.pending() if i["due"] <= now - 2]
        self._deliver_all(late, now)
        return late

    def tick(self, now: float | None = None):
        now = now or time.time()
        there = self.pending()
        due = [i for i in there if i["due"] <= now]
        self._deliver_all(due, now)
        if any(i["kind"] in RINGS for i in due):
            self._rang = now
        self._wake_for(there, now)

    def _wake_for(self, there: list[dict], now: float):
        """Keep the wake timer on the next alarm, and the laptop awake from then until it has rung."""
        if self._wake is None:
            return
        coming = min((i["due"] for i in there if i["kind"] in RINGS and i["due"] > now), default=None)
        if coming is None or coming - WAKE_EARLY > now:            # (within those last seconds the timer has done its work)
            self._wake.set(coming and coming - WAKE_EARLY)
        self._wake.stay_awake(coming is not None and coming - now <= WAKE_EARLY + 5 or now - self._rang < 200)

    # ── battery ──
    def battery_levels(self) -> dict:
        return {"low": int(self.setting("battery_low", 20)), "critical": int(self.setting("battery_critical", 10)),
                "full": self.setting("battery_full", "on") == "on"}

    def check_battery(self, percent: float | None = None, plugged: bool | None = None):
        if percent is None:
            import psutil
            b = psutil.sensors_battery()
            if b is None:
                return
            percent, plugged = b.percent, b.power_plugged
        lv, st = self.battery_levels(), self._battery_state
        p = int(round(percent))
        alerts = []
        if not plugged:
            if p <= lv["critical"] and not st.get("critical"):
                st["critical"] = st["low"] = True
                alerts.append("critical")
            elif p <= lv["low"] and not st.get("low"):
                st["low"] = True
                alerts.append("low")
        if plugged or p > lv["low"] + 3:       # charging again: the warnings can fire next time
            st["low"] = st["critical"] = False
        if plugged and lv["full"] and p >= 100 and not st.get("full"):
            st["full"] = True
            alerts.append("full")
        if not plugged or p < 95:
            st["full"] = False
        for a in alerts:
            if self.on_battery:
                try:
                    self.on_battery(a, p, bool(plugged))
                except Exception:
                    log.exception("battery alert failed")
        return alerts

    # ── the loop ──
    def start(self):
        threading.Thread(target=self._run, name="scheduler", daemon=True).start()

    def stop(self):
        self._stop.set()

    def close(self):
        self._stop.set()
        with self._lock:
            if self._db is not None:
                try:
                    self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                except sqlite3.Error:
                    pass
                try:
                    self._db.close()
                except sqlite3.Error:
                    pass
                self._db = None

    def _run(self):
        try:
            self.catch_up()
        except Exception:
            log.exception("catching up on missed reminders failed")
        try:
            self._wake = WakeTimer()
        except Exception:
            log.exception("no wake timer: alarms can't wake a sleeping laptop")
        n = 0
        while not self._stop.wait(1.0):
            try:
                self.tick()
                if n % 60 == 0:
                    self.check_battery()
            except Exception:
                log.exception("scheduler tick failed")
            n += 1
        if self._wake is not None:
            self._wake.close()
