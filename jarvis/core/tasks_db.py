"""Persistent record of tasks, plan steps and every action Junior takes (data/tasks.db).

This is what lets Junior (and you) tell what was actually done, what failed, and what was abandoned when you
said stop or changed your mind. It survives restarts, so an interrupted task can be resumed.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time

from ..config import DATA
from .redact import redact as _redact
from .redact import redact_args

ACTIVE = ("planned", "running", "waiting_user", "paused")


def redact(text) -> str:
    """Without secrets, and without half emojis (SQLite refuses those, and the whole request would fail)."""
    return _redact(text).encode("utf-8", "replace").decode("utf-8")


def kept(text: str, most: int = 4000) -> str:
    """As much of a result as the record holds; where it was cut is said, so nobody takes the rest for missing."""
    return text if len(text) <= most else text[:most] + " [shortened for you only, the agent read all of it]"


_TASK_COLS = ("id", "created", "updated", "request", "kind", "status", "goal", "result", "voice", "verified")
_UPDATABLE_TASK_COLS = frozenset({"updated", "request", "kind", "status", "goal", "result", "voice", "verified"})


class TaskDB:
    def __init__(self, path=None):
        self.path = path or DATA / "tasks.db"
        self.lock = threading.Lock()
        self.db = sqlite3.connect(str(self.path), check_same_thread=False, timeout=5.0)
        self.db.executescript("""
            PRAGMA busy_timeout=5000;
            PRAGMA journal_mode=WAL;       -- every step and action is saved: 0.1 ms instead of 20-400 ms on this disk
            PRAGMA synchronous=NORMAL;
            PRAGMA wal_autocheckpoint=200;
            PRAGMA journal_size_limit=1048576;
            CREATE TABLE IF NOT EXISTS tasks(
                id INTEGER PRIMARY KEY, created REAL, updated REAL, request TEXT, kind TEXT,
                status TEXT, goal TEXT, result TEXT, voice INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS steps(
                id INTEGER PRIMARY KEY, task_id INTEGER, idx INTEGER, text TEXT, done_when TEXT,
                status TEXT, note TEXT, updated REAL);
            CREATE TABLE IF NOT EXISTS actions(
                id INTEGER PRIMARY KEY, task_id INTEGER, step_idx INTEGER, ts REAL, tool TEXT, args TEXT,
                tier TEXT, status TEXT, result TEXT, seconds REAL);
            CREATE INDEX IF NOT EXISTS actions_task ON actions(task_id);
            CREATE INDEX IF NOT EXISTS steps_task ON steps(task_id);
        """)
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(tasks)")}
        if "verified" not in cols:   # added in Phase 1: the verifier's verdict ("" = not checked)
            self.db.execute("ALTER TABLE tasks ADD COLUMN verified TEXT DEFAULT ''")
        self.db.commit()
        try:
            self.db.execute("PRAGMA wal_checkpoint(PASSIVE)")
        except sqlite3.Error:
            pass

    def close(self):
        with self.lock:
            if self.db is None:
                return
            try:
                self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
            try:
                self.db.close()
            except sqlite3.Error:
                pass
            self.db = None

    def mark_interrupted(self) -> list[dict]:
        """At start-up: tasks that were running when Junior stopped become 'interrupted' (resumable)."""
        found = [t for t in self.unfinished(24) if t["status"] in ("running", "waiting_user", "planned")]
        for t in found:
            self.set_task(t["id"], status="interrupted")
            t["status"] = "interrupted"
        return found

    def resumable(self, max_age_hours: float = 24) -> dict | None:
        """The most recent task, if it was left unfinished (interrupted, paused, stopped or incomplete)."""
        # an instant answer in between ("what's the time?") doesn't make it forget the job
        t = next((x for x in self.recent_tasks(8) if x["kind"] != "instant"), None)
        if (t and t["status"] in ("interrupted", "paused", "cancelled", "incomplete", "failed")
                and time.time() - t["updated"] < max_age_hours * 3600):
            return t
        return None

    # ── tasks ──
    def new_task(self, request: str, kind: str = "task", voice: bool = False) -> int:
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO tasks(created, updated, request, kind, status, goal, result, voice) "
                "VALUES (?,?,?,?,?,?,?,?)", (time.time(), time.time(), redact(request)[:4000], kind, "running",
                                             "", "", int(voice)))
            self.db.commit()
            return cur.lastrowid

    def set_task(self, task_id: int, **fields):
        if not task_id or not fields:
            return
        fields = {k: v for k, v in fields.items() if k in _UPDATABLE_TASK_COLS}
        if not fields:
            return
        fields["updated"] = time.time()
        for k in ("goal", "result", "request"):
            if k in fields:
                fields[k] = redact(fields[k])[:4000]
        cols = ", ".join(f"{k}=?" for k in fields)
        with self.lock:
            self.db.execute(f"UPDATE tasks SET {cols} WHERE id=?", (*fields.values(), task_id))
            self.db.commit()

    def task(self, task_id: int) -> dict | None:
        with self.lock:
            row = self.db.execute(f"SELECT {', '.join(_TASK_COLS)} FROM tasks WHERE id=?", (task_id,)).fetchone()
        return dict(zip(_TASK_COLS, row)) if row else None

    def unfinished(self, max_age_hours: float = 12) -> list[dict]:
        cutoff = time.time() - max_age_hours * 3600
        with self.lock:
            rows = self.db.execute(
                f"SELECT {', '.join(_TASK_COLS)} FROM tasks WHERE status IN ({','.join('?' * len(ACTIVE))}) AND updated > ? "
                "ORDER BY id DESC", (*ACTIVE, cutoff)).fetchall()
        return [dict(zip(_TASK_COLS, r)) for r in rows]

    def recent_tasks(self, n: int = 10) -> list[dict]:
        with self.lock:
            rows = self.db.execute(f"SELECT {', '.join(_TASK_COLS)} FROM tasks ORDER BY id DESC LIMIT ?", (n,)).fetchall()
        return [dict(zip(_TASK_COLS, r)) for r in rows]

    # ── plan steps ──
    def set_plan(self, task_id: int, steps: list[dict]):
        with self.lock:
            self.db.execute("DELETE FROM steps WHERE task_id=?", (task_id,))
            for i, s in enumerate(steps, 1):
                self.db.execute("INSERT INTO steps(task_id, idx, text, done_when, status, note, updated) "
                                "VALUES (?,?,?,?,?,?,?)", (task_id, i, redact(s.get("text", ""))[:500],
                                                           redact(s.get("done_when", ""))[:300],
                                                           s.get("status", "pending"), "", time.time()))
            self.db.commit()

    def set_step(self, task_id: int, idx: int, status: str, note: str = ""):
        with self.lock:
            self.db.execute("UPDATE steps SET status=?, note=?, updated=? WHERE task_id=? AND idx=?",
                            (status, redact(note)[:500], time.time(), task_id, idx))
            self.db.commit()

    def steps(self, task_id: int) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT idx, text, done_when, status, note FROM steps WHERE task_id=? "
                                   "ORDER BY idx", (task_id,)).fetchall()
        return [dict(zip(("idx", "text", "done_when", "status", "note"), r)) for r in rows]

    # ── actions ──
    def add_action(self, task_id: int | None, tool: str, args: dict, tier: str, status: str, result: str,
                   seconds: float = 0.0, step_idx: int = 0) -> int:
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO actions(task_id, step_idx, ts, tool, args, tier, status, result, seconds) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (task_id or 0, step_idx, time.time(), tool,
                 json.dumps(redact_args(args), ensure_ascii=False, default=str).encode("utf-8", "replace").decode("utf-8")[:1500], tier, status,
                 kept(redact(result)), round(seconds, 2)))
            self.db.commit()
            return cur.lastrowid

    def actions(self, task_id: int) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT step_idx, tool, args, tier, status, result, seconds FROM actions "
                                   "WHERE task_id=? ORDER BY id", (task_id,)).fetchall()
        return [dict(zip(("step", "tool", "args", "tier", "status", "result", "seconds"), r)) for r in rows]

    def summary(self, task_id: int, limit: int = 12) -> str:
        """One line per action: what Junior did and how it ended (for history and reports)."""
        acts = [a for a in self.actions(task_id) if a["tool"] not in ("step", "plan", "use_tools")]
        mark = {"ok": "done", "error": "failed", "cancelled": "cancelled", "timeout": "timed out",
                "denied": "not allowed", "refused": "refused"}
        lines = []
        skip = len(acts) - limit
        if skip > 0:
            lines.append(f"({skip} earlier actions)")
        for a in acts[-limit:]:
            try:
                args = json.loads(a["args"])
            except ValueError:
                args = {}
            brief = ", ".join(f"{k}={str(v)[:40]}" for k, v in list(args.items())[:3])
            lines.append(f"{mark.get(a['status'], a['status'])}: {a['tool']}({brief})")
        return "; ".join(lines)
