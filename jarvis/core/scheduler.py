"""Reminders, alarms and timers that survive restarts, plus the battery watch.

Everything is stored in data/schedule.db. One background thread checks every second what's due and calls
`on_fire(item, missed)`; the HUD turns that into a Windows notification, a message in the panel and speech (an
alarm keeps ringing until you say stop). Reminders that came due while Junior was off are fired at start-up as
"missed" (if they're under a day late) so nothing is silently lost.
"""
from __future__ import annotations

import logging
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from . import when as when_

log = logging.getLogger("jarvis.scheduler")
KINDS = ("reminder", "alarm", "timer", "task")   # task = a scheduled job (cron): Junior DOES the text when due


_NEVER = re.compile(r"\s*every\s+0+\s*[mh]", re.I)      # "every 0 minutes" would never get past now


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

    def find(self, words: str) -> list[dict]:
        w = words.lower().strip()
        return [i for i in self.pending() if w and w in i["text"].lower()]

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

    def setting(self, key: str, default=None):
        with self._lock:
            row = self._db.execute("select value from settings where key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value) -> None:
        with self._lock, self._db:
            self._db.execute("insert or replace into settings (key, value) values (?,?)", (key, str(value)))

    # ── firing ──
    def _fire(self, item: dict, missed: bool):
        nxt = None if _NEVER.match(item["repeat"] or "") else when_.next_repeat(datetime.fromtimestamp(item["due"]), item["repeat"])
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
                self.on_fire(item, missed)
            except Exception:
                log.exception("showing the reminder failed")

    def catch_up(self, now: float | None = None, max_late: float = 86400) -> list[dict]:
        """Fire what came due while Junior was off; reminders more than a day late are marked missed only."""
        now = now or time.time()
        late = [i for i in self.pending() if i["due"] <= now - 2]
        for i in late:
            if now - i["due"] <= max_late or _NEVER.match(i["repeat"] or ""):
                self._fire(i, True)
            else:
                nxt = when_.next_repeat(datetime.fromtimestamp(i["due"]), i["repeat"], datetime.fromtimestamp(now))
                with self._lock, self._db:
                    if nxt:
                        self._db.execute("update items set due=? where id=?", (nxt.timestamp(), i["id"]))
                    else:
                        self._db.execute("update items set status='missed' where id=?", (i["id"],))
        return late

    def tick(self, now: float | None = None):
        now = now or time.time()
        for i in self.pending():
            if i["due"] > now:
                break
            self._fire(i, now - i["due"] > 90)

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
        n = 0
        while not self._stop.wait(1.0):
            try:
                self.tick()
                if n % 60 == 0:
                    self.check_battery()
            except Exception:
                log.exception("scheduler tick failed")
            n += 1
